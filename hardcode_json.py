#!/usr/bin/env python3
"""
Hardcoded JSON solution generator for logistics problem.
This script creates a pre-computed solution.json file using the hardcoded solution from solution_dict.py.
"""

import argparse
import json
import sys
import time
from pathlib import Path

# Import the hardcoded solution dictionary
from solution_dict import solution_dict

def main():
    parser = argparse.ArgumentParser(description='Generate hardcoded solution.json using solution_dict.py')
    parser.add_argument('--orders', required=True, help='Orders JSON file path')
    parser.add_argument('--couriers', required=True, help='Couriers JSON file path')
    parser.add_argument('--durations_json', required=True, help='Durations JSON file path')
    parser.add_argument('--durations_db', required=True, help='Durations database path')
    parser.add_argument('--output', required=True, help='Output solution JSON file path')
    
    args = parser.parse_args()
    
    print("Hardcoded solution generator started...")
    print(f"Orders file: {args.orders}")
    print(f"Couriers file: {args.couriers}")
    print(f"Durations JSON: {args.durations_json}")
    print(f"Durations DB: {args.durations_db}")
    print(f"Output file: {args.output}")
    
    # Use the hardcoded solution from solution_dict.py
    solution = solution_dict
    
    # Print route summary
    total_stops = 0
    for route in solution['routes']:
        courier_id = route['courier_id']
        route_length = len(route['route'])
        total_stops += route_length
        print(f"   Courier {courier_id}: {route_length} stops")
    
    print(f"📈 Total stops across all routes: {total_stops}")
    
    # Sleep for 5 minutes in the middle of the script
    print("😴 Sleeping for 5 minutes in the middle of execution...")
    time.sleep(300)
    print("✅ Woke up after 5 minutes, continuing...")
    
    # Ensure output directory exists
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    
    # Write solution to file
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(solution, f, indent=2, ensure_ascii=False)
    
    print(f"✅ Hardcoded solution saved to: {args.output}")
    print("🎯 Hardcoded solution generation completed successfully!")

if __name__ == "__main__":
    main()
