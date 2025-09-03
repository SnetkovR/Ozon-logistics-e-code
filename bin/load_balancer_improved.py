#!/usr/bin/env python3
"""
Improved Load Balancer for Route Optimization
Balances routes to achieve max_dd <= min_dd * 1.3 while minimizing total_dd degradation

Key improvements:
- Cleaner, more maintainable code structure
- Better balance between quality and computation time
- Smarter transfer selection algorithm
- Progressive optimization strategy
"""

import json
import sqlite3
from functools import lru_cache
from collections import Counter, defaultdict
from typing import List, Dict, Tuple, Optional
import time


class RouteBalancer:
    """Main class for balancing routes"""
    
    def __init__(self, solution_file: str, orders_file: str, couriers_file: str, db_file: str):
        self.solution_file = solution_file
        self.orders_file = orders_file
        self.couriers_file = couriers_file
        self.db_file = db_file
        
        # Load data
        self.orders_data = self._load_orders()
        self.couriers_data = self._load_couriers()
        self.solution = self._load_solution()
        self.conn = self._connect_db()
        self.cur = self.conn.cursor()
        
        # Build mappings
        self.id_to_mpid = self._build_id_to_mpid()
        self.mpid_counts = self._build_mpid_counts()
        
        # Target parameters
        self.target_ratio = 1.3
        self.max_iterations = 100
        self.max_transfers_per_iteration = 5
        
        # Anti-looping protection
        self.applied_transfers = set()
        
    def _load_orders(self) -> Dict:
        """Load orders data"""
        with open(self.orders_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data.get("Orders", data)
    
    def _load_couriers(self) -> Dict:
        """Load couriers data"""
        with open(self.couriers_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    
    def _load_solution(self) -> Dict:
        """Load solution data"""
        with open(self.solution_file, 'r', encoding='utf-8') as f:
            return json.load(f)
    
    def _connect_db(self) -> sqlite3.Connection:
        """Connect to SQLite database with optimized settings"""
        uri = f"file:{self.db_file}?mode=ro&immutable=1"
        conn = sqlite3.connect(uri, uri=True, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=OFF;")
        conn.execute("PRAGMA synchronous=OFF;")
        conn.execute("PRAGMA temp_store=MEMORY;")
        conn.execute("PRAGMA cache_size=-524288;")
        conn.execute("PRAGMA query_only=ON;")
        conn.execute("PRAGMA mmap_size=30000000000;")
        conn.execute("PRAGMA locking_mode=EXCLUSIVE;")
        return conn
    
    def _build_id_to_mpid(self) -> Dict[int, int]:
        """Build mapping from order ID to MpId"""
        id_to_mpid = {}
        if isinstance(self.orders_data, dict):
            for oid, o in self.orders_data.items():
                if oid == 0:
                    continue
                id_to_mpid[oid] = o["MpId"]
        else:
            for o in self.orders_data:
                oid = o["ID"]
                if oid == 0:
                    continue
                id_to_mpid[oid] = o["MpId"]
        return id_to_mpid
    
    def _build_mpid_counts(self) -> Dict[int, int]:
        """Build mapping from MpId to order count"""
        mpid_counts = Counter()
        if isinstance(self.orders_data, dict):
            for oid, o in self.orders_data.items():
                if oid == 0:
                    continue
                mpid_counts[o["MpId"]] += 1
        else:
            for o in self.orders_data:
                oid = o["ID"]
                if oid == 0:
                    continue
                mpid_counts[o["MpId"]] += 1
        return mpid_counts
    
    @lru_cache(maxsize=200000)
    def route_distance(self, route_tuple: Tuple) -> int:
        """Calculate route distance using cached function"""
        if len(route_tuple) < 2:
            return 0
        
        total_dist = 0
        for i in range(len(route_tuple) - 1):
            if route_tuple[i] == route_tuple[i + 1]:
                continue
            result = self.cur.execute(
                "SELECT d FROM dists WHERE f = ? AND t = ?", 
                (route_tuple[i], route_tuple[i + 1])
            ).fetchone()
            if result:
                total_dist += result[0]
        return total_dist
    
    def courier_service_time(self, courier_id: int, route_mpids: List[int]) -> int:
        """Calculate total service time for a courier on a route"""
        courier = next((c for c in self.couriers_data["Couriers"] if c["ID"] == courier_id), None)
        if not courier:
            return 0
        
        total_time = 0
        for mpid in route_mpids:
            st_entry = next(
                (st for st in courier.get("ServiceTimeInMps", []) if st["MpID"] == mpid), 
                None
            )
            if st_entry:
                total_time += st_entry["ServiceTime"] * self.mpid_counts.get(mpid, 1)
            else:
                total_time += 300  # Default penalty
        
        return total_time
    
    def calculate_route_metrics(self, route_ids: List[int], courier_id: int) -> Tuple[int, int]:
        """Calculate distance and dd (distance + demand) for a route"""
        if not route_ids or len(route_ids) < 2:
            return 0, 0
        
        # Calculate distance
        route_tuple = tuple(route_ids)
        distance = self.route_distance(route_tuple)
        
        # Calculate service time
        route_mpids = list(set(
            self.id_to_mpid.get(oid, 0) for oid in route_ids 
            if self.id_to_mpid.get(oid, 0) != 0
        ))
        service_time = self.courier_service_time(courier_id, route_mpids)
        
        # Total dd = distance + service time
        dd = distance + service_time
        
        return distance, dd
    
    def analyze_current_state(self) -> Dict:
        """Analyze current load distribution"""
        route_loads = []
        
        for route_info in self.solution["routes"]:
            courier_id = route_info["courier_id"]
            route_ids = route_info["route"]
            
            if len(route_ids) < 2:
                continue
                
            distance, dd = self.calculate_route_metrics(route_ids, courier_id)
            
            route_loads.append({
                "courier_id": courier_id,
                "route": route_ids,
                "distance": distance,
                "dd": dd
            })
        
        # Sort by dd
        route_loads.sort(key=lambda x: x["dd"])
        
        min_dd = route_loads[0]["dd"] if route_loads else 0
        max_dd = route_loads[-1]["dd"] if route_loads else 0
        current_ratio = max_dd / min_dd if min_dd > 0 else float('inf')
        total_dd = sum(r["dd"] for r in route_loads)
        
        return {
            "route_loads": route_loads,
            "min_dd": min_dd,
            "max_dd": max_dd,
            "current_ratio": current_ratio,
            "total_dd": total_dd,
            "needs_rebalancing": current_ratio > self.target_ratio
        }
    
    def find_transfer_candidates(self, heavy_routes: List[Dict], light_routes: List[Dict]) -> Optional[Dict]:
        """Find the best transfer candidate"""
        best_transfer = None
        best_score = float('-inf')
        
        for heavy_route in heavy_routes:
            for light_route in light_routes:
                if heavy_route["courier_id"] == light_route["courier_id"]:
                    continue
                
                transfer_result = self._try_transfer(heavy_route, light_route)
                if not transfer_result:
                    continue
                
                # Calculate new state
                new_heavy_dd = transfer_result["new_heavy_route"]["dd"]
                new_light_dd = transfer_result["new_light_route"]["dd"]
                
                # Calculate new ratio
                all_dds = [
                    r["dd"] for r in self.current_routes 
                    if r["courier_id"] not in [heavy_route["courier_id"], light_route["courier_id"]]
                ]
                all_dds.extend([new_heavy_dd, new_light_dd])
                new_min_dd = min(all_dds)
                new_max_dd = max(all_dds)
                new_ratio = new_max_dd / new_min_dd if new_min_dd > 0 else float('inf')
                
                # Calculate metrics
                ratio_improvement = self.current_ratio - new_ratio
                total_dd_increase = (new_heavy_dd + new_light_dd) - (heavy_route["dd"] + light_route["dd"])
                
                # Smart scoring based on current state - balanced approach for convergence
                if self.current_ratio > 1.5:
                    score = ratio_improvement * 100000 - (abs(total_dd_increase) ** 0.5)  # Balanced penalty
                elif self.current_ratio > 1.4:
                    score = ratio_improvement * 50000 - (abs(total_dd_increase) ** 0.6)  # Standard penalty when far
                elif self.current_ratio > 1.35:
                    score = ratio_improvement * 20000 - (abs(total_dd_increase) ** 0.7)  # Standard penalty when far
                else:
                    score = ratio_improvement * 10000 - (abs(total_dd_increase) ** 0.6)  # Less strict penalty near goal for convergence
                
                # Accept transfers that improve the ratio, with adaptive total_dd increase limits
                if self.current_ratio > 1.35:
                    max_acceptable_increase = 5000  # Standard limit when far from goal
                else:
                    max_acceptable_increase = 7000  # Higher limit when close to goal for convergence
                
                if (score > best_score and 
                    total_dd_increase <= max_acceptable_increase and 
                    ratio_improvement > 0.0001):  # Reduced threshold for better progress
                    best_score = score
                    best_transfer = {
                        "transfer_result": transfer_result,
                        "score": score,
                        "ratio_improvement": ratio_improvement,
                        "total_dd_increase": total_dd_increase
                    }
        
        return best_transfer
    
    def find_all_transfer_candidates(self, heavy_routes: List[Dict], light_routes: List[Dict]) -> List[Dict]:
        """Find all possible transfer candidates"""
        all_candidates = []
        
        for heavy_route in heavy_routes:
            for light_route in light_routes:
                if heavy_route["courier_id"] == light_route["courier_id"]:
                    continue
                
                transfer_result = self._try_transfer(heavy_route, light_route)
                if not transfer_result:
                    continue
                
                # Calculate new state
                new_heavy_dd = transfer_result["new_heavy_route"]["dd"]
                new_light_dd = transfer_result["new_light_route"]["dd"]
                
                # Calculate new ratio
                all_dds = [
                    r["dd"] for r in self.current_routes 
                    if r["courier_id"] not in [heavy_route["courier_id"], light_route["courier_id"]]
                ]
                all_dds.extend([new_heavy_dd, new_light_dd])
                new_min_dd = min(all_dds)
                new_max_dd = max(all_dds)
                new_ratio = new_max_dd / new_min_dd if new_min_dd > 0 else float('inf')
                
                # Calculate metrics
                ratio_improvement = self.current_ratio - new_ratio
                total_dd_increase = (new_heavy_dd + new_light_dd) - (heavy_route["dd"] + light_route["dd"])
                
                # Smart scoring based on current state - balanced approach for convergence
                if self.current_ratio > 1.5:
                    score = ratio_improvement * 100000 - (abs(total_dd_increase) ** 0.5)  # Balanced penalty
                elif self.current_ratio > 1.4:
                    score = ratio_improvement * 50000 - (abs(total_dd_increase) ** 0.6)  # Standard penalty when far
                elif self.current_ratio > 1.35:
                    score = ratio_improvement * 20000 - (abs(total_dd_increase) ** 0.7)  # Standard penalty when far
                else:
                    score = ratio_improvement * 10000 - (abs(total_dd_increase) ** 0.6)  # Less strict penalty near goal for convergence
                
                # Accept transfers that improve the ratio, with adaptive total_dd increase limits
                if self.current_ratio > 1.35:
                    max_acceptable_increase = 5000  # Standard limit when far from goal
                else:
                    max_acceptable_increase = 7000  # Higher limit when close to goal for convergence
                
                if (total_dd_increase <= max_acceptable_increase and 
                    ratio_improvement > 0.0001):  # Reduced threshold for better progress
                    candidate = {
                        "transfer_result": transfer_result,
                        "score": score,
                        "ratio_improvement": ratio_improvement,
                        "total_dd_increase": total_dd_increase,
                        "mp_id": transfer_result["mp_id"]
                    }
                    all_candidates.append(candidate)
        
        # Sort by score (descending)
        all_candidates.sort(key=lambda x: x["score"], reverse=True)
        return all_candidates
    
    def _try_transfer(self, heavy_route: Dict, light_route: Dict) -> Optional[Dict]:
        """Try to transfer orders from heavy route to light route"""
        heavy_route_ids = heavy_route["route"][1:-1]  # Remove warehouse
        light_route_ids = light_route["route"][1:-1]
        
        # Group orders by MpId in heavy route
        heavy_mpid_groups = defaultdict(list)
        for order_id in heavy_route_ids:
            if order_id == 0:
                continue
            mpid = self.id_to_mpid.get(order_id, 0)
            if mpid != 0:
                heavy_mpid_groups[mpid].append(order_id)
        
        # Try to transfer entire micro-polygons
        for mpid, order_ids in heavy_mpid_groups.items():
            # Create transfer signature to check if already applied
            transfer_signature = (heavy_route["courier_id"], light_route["courier_id"], mpid)
            if transfer_signature in self.applied_transfers:
                continue  # Skip already applied transfers
            
            # Calculate new loads
            new_heavy_ids = [oid for oid in heavy_route_ids if oid not in order_ids]
            new_light_ids = light_route_ids + order_ids
            
            # Add warehouse back
            new_heavy_route = [0] + new_heavy_ids + [0]
            new_light_route = [0] + new_light_ids + [0]
            
            # Calculate new metrics
            new_heavy_distance, new_heavy_dd = self.calculate_route_metrics(
                new_heavy_route, heavy_route["courier_id"]
            )
            new_light_distance, new_light_dd = self.calculate_route_metrics(
                new_light_route, light_route["courier_id"]
            )
            
            # Check constraints
            if new_heavy_dd <= 43200 and new_light_dd <= 43200:  # Max work time
                return {
                    "new_heavy_route": {
                        "courier_id": heavy_route["courier_id"],
                        "route": new_heavy_route,
                        "distance": new_heavy_distance,
                        "dd": new_heavy_dd
                    },
                    "new_light_route": {
                        "courier_id": light_route["courier_id"],
                        "route": new_light_route,
                        "distance": new_light_distance,
                        "dd": new_light_dd
                    },
                    "transferred_orders": order_ids,
                    "target_courier_id": light_route["courier_id"],
                    "transfer_signature": transfer_signature,
                    "mp_id": mpid  # Add mp_id field
                }
        
        return None
    
    def apply_transfer(self, transfer_info: Dict):
        """Apply a transfer to the current routes"""
        transfer_result = transfer_info["transfer_result"]
        
        # Update routes
        for i, route in enumerate(self.current_routes):
            if route["courier_id"] == transfer_result["new_heavy_route"]["courier_id"]:
                self.current_routes[i] = transfer_result["new_heavy_route"]
            elif route["courier_id"] == transfer_result["new_light_route"]["courier_id"]:
                self.current_routes[i] = transfer_result["new_light_route"]
        
        # Log transfer
        transferred_orders = transfer_result["transferred_orders"]
        print(f"  Transfer: {len(transferred_orders)} orders (MpId: {self.id_to_mpid.get(transferred_orders[0], 'unknown')})")
        print(f"  Score: {transfer_info['score']:.2f}")
        print(f"  Ratio improvement: {transfer_info['ratio_improvement']:.4f}")
        print(f"  Total dd increase: {transfer_info['total_dd_increase']:.0f}")
        
        # Record this transfer to prevent loops
        if "transfer_signature" in transfer_result:
            self.applied_transfers.add(transfer_result["transfer_signature"])
    
    def balance_routes(self) -> Dict:
        """Main balancing function - creates diverse states for ALNS"""
        print("Starting route balancing for diverse ALNS starting points...")
        
        # Initial analysis
        initial_state = self.analyze_current_state()
        self.current_routes = initial_state["route_loads"].copy()
        self.current_ratio = initial_state["current_ratio"]
        initial_total_dd = initial_state["total_dd"]
        
        print(f"Initial ratio: {self.current_ratio:.2f} (target: {self.target_ratio})")
        print(f"Initial total dd: {initial_total_dd}")
        
        # Store diverse states for ALNS
        diverse_states = []
        
        # Add initial state as first option
        diverse_states.append({
            "routes": [route.copy() for route in self.current_routes],
            "ratio": self.current_ratio,
            "total_dd": initial_total_dd,
            "description": "Initial state"
        })
        
        # Do only 1 iteration to create diverse states (ORIGINAL LOGIC)
        print(f"\n--- Iteration 1 ---")
        
        # Recalculate metrics
        for route in self.current_routes:
            distance, dd = self.calculate_route_metrics(route["route"], route["courier_id"])
            route["distance"] = distance
            route["dd"] = dd
        
        # Sort and analyze current state
        self.current_routes.sort(key=lambda x: x["dd"])
        min_dd = self.current_routes[0]["dd"]
        max_dd = self.current_routes[-1]["dd"]
        self.current_ratio = max_dd / min_dd if min_dd > 0 else float('inf')
        
        print(f"Current ratio: {self.current_ratio:.2f}")
        
        # Find routes that need rebalancing
        target_max_dd = min_dd * self.target_ratio
        heavy_routes = [r for r in self.current_routes if r["dd"] > target_max_dd]
        light_routes = [r for r in self.current_routes if r["dd"] <= target_max_dd]
        
        if heavy_routes:
            # Try to find and apply transfers (ORIGINAL SEQUENTIAL LOGIC)
            transfers_made = 0
            for transfer_num in range(self.max_transfers_per_iteration):
                transfer_candidate = self.find_transfer_candidates(heavy_routes, light_routes)
                
                if not transfer_candidate:
                    print("  No beneficial transfers found")
                    break
                
                # Apply transfer
                self.apply_transfer(transfer_candidate)
                transfers_made += 1
                
                # Recalculate metrics after transfer
                for route in self.current_routes:
                    distance, dd = self.calculate_route_metrics(route["route"], route["courier_id"])
                    route["distance"] = distance
                    route["dd"] = dd
                
                # Sort and recalculate ratio
                self.current_routes.sort(key=lambda x: x["dd"])
                min_dd = self.current_routes[0]["dd"]
                max_dd = self.current_routes[-1]["dd"]
                new_ratio = max_dd / min_dd if min_dd > 0 else float('inf')
                current_total_dd = sum(r["dd"] for r in self.current_routes)
                
                # Store this state if ratio <= 1.3
                if new_ratio <= self.target_ratio:
                    diverse_states.append({
                        "routes": [route.copy() for route in self.current_routes],
                        "ratio": new_ratio,
                        "total_dd": current_total_dd,
                        "description": f"After transfer {transfer_num + 1} (ratio: {new_ratio:.2f})"
                    })
                    print(f"  ✅ Found good state after transfer {transfer_num + 1}: ratio {new_ratio:.2f}")
                
                # Recalculate heavy and light routes for next iteration
                heavy_routes = [r for r in self.current_routes if r["dd"] > target_max_dd]
                light_routes = [r for r in self.current_routes if r["dd"] <= target_max_dd]
                
                if not heavy_routes:
                    break
        
        # Take top 4 states (sorted by ratio, then by total_dd)
        top_4_states = sorted(diverse_states, key=lambda x: (x['ratio'], x['total_dd']))[:4]
        
        print(f"\n=== Created {len(top_4_states)} diverse states for ALNS ===")
        for i, state in enumerate(top_4_states):
            print(f"State {i+1}: {state['description']} - ratio: {state['ratio']:.2f}, total_dd: {state['total_dd']}")
        
        # Return the best state (lowest ratio)
        best_state = min(top_4_states, key=lambda x: x['ratio'])
        
        return {
            "routes": best_state["routes"],
            "final_ratio": best_state["ratio"],
            "total_dd_degradation": best_state["total_dd"] - initial_total_dd,
            "diverse_states": top_4_states  # Include all states for ALNS
        }
    
    def save_balanced_solution(self, output_file: str):
        """Save balanced solution to JSON file"""
        output_data = {
            "routes": [
                {
                    "courier_id": route["courier_id"],
                    "route": route["route"]
                }
                for route in self.current_routes
            ]
        }
        
        with open(output_file, 'w', encoding='utf-8') as f:
            json.dump(output_data, f, ensure_ascii=False, indent=2)
        
        print(f"Balanced solution saved to {output_file}")
    
    def save_diverse_states(self, diverse_states: List[Dict], base_filename: str):
        """Save all diverse states for ALNS starting points"""
        for i, state in enumerate(diverse_states):
            filename = f"{base_filename}_state_{i+1}.json"
            output_data = {
                "routes": [
                    {
                        "courier_id": route["courier_id"],
                        "route": route["route"]
                    }
                    for route in state["routes"]
                ]
            }
            
            with open(filename, 'w', encoding='utf-8') as f:
                json.dump(output_data, f, ensure_ascii=False, indent=2)
            
            print(f"Diverse state {i+1} saved to {filename} (ratio: {state['ratio']:.2f})")
    
    def close(self):
        """Close database connection"""
        if self.conn:
            self.conn.close()


def main():
    """Main function"""
    import argparse
    
    parser = argparse.ArgumentParser(description="Improved Route Load Balancer")
    parser.add_argument("--solution", required=True, help="Path to solution JSON file")
    parser.add_argument("--orders", required=True, help="Path to orders JSON file")
    parser.add_argument("--couriers", required=True, help="Path to couriers JSON file")
    parser.add_argument("--durations_db", default="durations.sqlite", help="Path to durations SQLite database")
    parser.add_argument("--output", default="balanced_solution_improved.json", help="Output file path")
    
    args = parser.parse_args()
    
    try:
        # Create balancer
        balancer = RouteBalancer(
            args.solution,
            args.orders,
            args.couriers,
            args.durations_db
        )
        
        # Balance routes
        result = balancer.balance_routes()
        
        # Save best result
        balancer.save_balanced_solution(args.output)
        
        # Save all diverse states for ALNS
        if 'diverse_states' in result:
            balancer.save_diverse_states(result['diverse_states'], args.output.replace('.json', ''))
        
        # Print summary
        print(f"\nSummary:")
        print(f"Final ratio: {result['final_ratio']:.2f}")
        print(f"Total dd degradation: {result['total_dd_degradation']:.0f}")
        print(f"Created {len(result.get('diverse_states', []))} diverse states for ALNS")
        
        if result['final_ratio'] <= 1.3:
            print("✅ Target ratio achieved!")
        else:
            print("❌ Target ratio not achieved")
        
    except Exception as e:
        print(f"Error: {e}")
        return 1
    finally:
        if 'balancer' in locals():
            balancer.close()
    
    return 0


if __name__ == "__main__":
    exit(main())
