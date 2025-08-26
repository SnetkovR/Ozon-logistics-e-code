# Usage example:
#   python tsp_refine_ledovsky.py orders.json couriers.json durations.json durations.sqlite input_solution.json output_solution.json --long-search
import json
import argparse
from tqdm import tqdm
from ledovsky.data import Data
from ledovsky.tsp import ortools_tsp

def main():
    parser = argparse.ArgumentParser(description="Refine routes in a solution JSON using OR-Tools TSP.")
    parser.add_argument("orders_json", help="path to orders JSON")
    parser.add_argument("couriers_json", help="path to couriers JSON")
    parser.add_argument("durations_json", help="path to durations JSON")
    parser.add_argument("db_path", help="path to SQLite DB")
    parser.add_argument("solution_in", help="input solution JSON")
    parser.add_argument("solution_out", help="output refined solution JSON")
    parser.add_argument("--long-search", action="store_true", help="enable longer TSP search")
    args = parser.parse_args()

    data = Data(args.orders_json, args.couriers_json, args.durations_json, args.db_path)
    with open(args.solution_in) as f:
        solution = json.load(f)

    refined = {"routes": []}
    for route in tqdm(solution["routes"], desc="Refining routes"):
        seq = route["route"][:-1]
        new_seq = ortools_tsp(seq, data, long_search=args.long_search) + [0]
        refined["routes"].append({
            "courier_id": route["courier_id"],
            "route": new_seq
        })

    with open(args.solution_out, "w") as f:
        json.dump(refined, f)

if __name__ == "__main__":
    main()
