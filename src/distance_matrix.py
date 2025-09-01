import numpy as np


class DistanceMatrix:
    def __init__(self, path: str):
        header = np.fromfile(path, dtype='<i4', count=2)
        if header.size != 2:
            raise ValueError('invalid matrix header')
        rows, cols = int(header[0]), int(header[1])
        matrix = np.fromfile(path, dtype='<i4', count=rows * cols, offset=8)
        if matrix.size != rows * cols:
            raise ValueError('invalid matrix data')
        self.rows = rows
        self.cols = cols
        self.matrix = matrix.reshape(rows, cols)
        print(self.matrix.shape)

    def dist(self, from_index: int, to_index: int) -> int:
        return int(self.matrix[from_index, to_index])


