import logging
import json
from pathlib import Path

import plotly.graph_objects as go

from ledovsky.data import Data


class Visualizer:
    def __init__(self, data: Data):
        self.logger = logging.getLogger('Visualizer')

        self.data = data


        # Color palette to draw lines on maps
        self.colors = ['#5f13e4', '#2a9d8f', '#688de8', '#f4a261', '#e76f51', '#000000', '#4cd1e0', '#e63946',
                       '#c671c3', '#457b9d', '#1dc805', '#ef476f', '#791e94', '#06d6a0', '#118ab2', '#073b4c',
                       '#614026', '#6a040f', '#9d0208', '#d00000', '#e85d04', '#f48c06', '#ffba08', '#ff006e',
                       '#8338ec', '#3a86ff', '#fb5607', '#02c39a', '#ffff3f', '#fd1d53', '#8cc265', '#540b0e',
                       '#9e2a2b', '#de73ff', '#fff3b0', '#335c67']

    def draw_routes(self, solution: dict, save_path: str = 'routes.html') -> None:
        """Generate an html plot of all vehicle routes in solution and save it"""
        
        fig = go.Figure()
        color_map = {}
        marker_color_map = {mpid: self.colors[idx % len(self.colors)] for idx, mpid in enumerate(self.data.mp_stats.keys())}
        marker_color_map[0] = '#000000'
        
        sorted_routes = sorted(solution['routes'], key=lambda x: x['courier_id'])
        for idx, vehicle in enumerate(sorted_routes):
            courier_id = vehicle['courier_id']
            color_map[courier_id] = self.colors[idx % len(self.colors)]

            # vectorized list comprehension
            lats = [self.data.orders[pid]['Lat'] for pid in vehicle['route']]
            lons = [self.data.orders[pid]['Long'] for pid in vehicle['route']]
            mpids = [self.data.orders[pid]['MpId'] for pid in vehicle['route']]

            fig.add_trace(go.Scattermapbox(
                name=f"Courier {courier_id+1}",
                mode="markers+lines",
                lat=lats,
                lon=lons,
                marker=dict(
                    symbol='circle',
                    color=[marker_color_map[mpid] for mpid in mpids],
                    size=6
                ),
                line=dict(
                    color=color_map[courier_id],
                    width=2
                ),
                hoverinfo="text",
                text=[f"Courier {courier_id+1} | Point {i} | Total time {self.data.seq_dist(vehicle['route'])}" for i in range(len(lats))],
            ))

        fig.update_layout(
            autosize=True,
            margin=dict(l=0, r=0, t=0, b=0),
            hovermode="closest",
            mapbox=dict(
                style="open-street-map",
                center=dict(lat=55.8, lon=36.4),
                zoom=8,
            ),
            template="plotly_white",
            legend=dict(y=0.94),
            width=None,
            height=None,
        )

        config = {
            "scrollZoom": True,   # enable mouse wheel zoom
            "responsive": True    # make it resize/fullscreen
        }

        # write responsive HTML
        fig.write_html(save_path, include_plotlyjs='cdn', full_html=True, config=config)
