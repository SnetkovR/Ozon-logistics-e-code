
# should take an existing solution path
# optimize using ortools_tsp
# save back
# args - solution-in and solution-out

# solution_after_tsp = {"routes": []}
# for route in tqdm(solution["routes"]):
#     new_route = {"courier_id": route["courier_id"]}
#     new_route["route"] = ortools_tsp(route["route"][:-1], data, long_search=True) + [0]
#     solution_after_tsp["routes"].append(new_route)