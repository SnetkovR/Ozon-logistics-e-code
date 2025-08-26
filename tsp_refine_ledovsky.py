# python tsp_refine_ledovsky.py  --orders ml_ozon_logistic_dataSetOrders.json --couriers ml_ozon_logistic_dataSetCouriers.json --durations_json ml_ozon_logistic_dataDurations.json --durations_db durations.sqlite --input input_solution.json --output output_solution.json --long-search
import json
import argparse
from tqdm import tqdm
from ledovsky.data import Data
from ledovsky.tsp import ortools_tsp

def main():
    parser = argparse.ArgumentParser(description="Refine routes in a solution JSON using OR-Tools TSP.")
    parser.add_argument("--orders",      required=True, help="path to orders JSON")
    parser.add_argument("--couriers",    required=True, help="path to couriers JSON")
    parser.add_argument("--durations_json", required=True, help="path to durations JSON")
    parser.add_argument("--durations_db",   required=True, help="path to SQLite DB")
    parser.add_argument("--input",       required=True, help="input solution JSON")
    parser.add_argument("--output",      required=True, help="output refined solution JSON")
    parser.add_argument("--long-search", action="store_true", help="enable longer TSP search")
    args = parser.parse_args()

    data = Data(args.orders, args.couriers, args.durations_json, args.durations_db)
    with open(args.input) as f:
        solution = json.load(f)

    refined = {"routes": []}
    for route in tqdm(solution["routes"], desc="Refining routes"):
        if len(route["route"]) <= 2:
            refined["routes"].append(route)
            continue
        seq = route["route"][:-1]
        new_seq = ortools_tsp(seq, data, long_search=args.long_search) + [0]
        if data.seq_dist(new_seq) < data.seq_dist(route["route"]):
            refined["routes"].append({
                "courier_id": route["courier_id"],
                "route": new_seq
            })
        else:
            refined["routes"].append(route)

    with open(args.output, "w") as f:
        json.dump(refined, f)

if __name__ == "__main__":
    main()
