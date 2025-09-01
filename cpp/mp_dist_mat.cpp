#include <iostream>
#include <vector>
#include <string>
#include <fstream>
#include <unordered_map>
#include <sstream>
#include <sys/mman.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
#include <limits>
#include <algorithm>
#include <cstdint>

struct MappedOrderMatrix {
    int fd = -1;
    const int32_t* base = nullptr;
    size_t length = 0;
    int32_t rows = 0;
    int32_t cols = 0;

    bool open_file(const char* filename) {
        fd = ::open(filename, O_RDONLY);
        if (fd == -1) return false;
        struct stat sb;
        if (fstat(fd, &sb) == -1) {
            ::close(fd);
            fd = -1;
            return false;
        }
        length = static_cast<size_t>(sb.st_size);
        void* mapped = mmap(nullptr, length, PROT_READ, MAP_PRIVATE, fd, 0);
        if (mapped == MAP_FAILED) {
            ::close(fd);
            fd = -1;
            return false;
        }
        if (length < 8) return false;
        base = reinterpret_cast<const int32_t*>(mapped);
        rows = base[0];
        cols = base[1];
        return true;
    }

    inline int32_t get(int32_t i, int32_t j) const {
        const int32_t* data = base + 2;
        return data[static_cast<size_t>(i) * cols + j];
    }

    void close_file() {
        if (base) {
            munmap((void*)base, length);
            base = nullptr;
        }
        if (fd != -1) {
            ::close(fd);
            fd = -1;
        }
    }

    ~MappedOrderMatrix() { close_file(); }
};


static std::vector<std::vector<int> > load_micropolygon_orders(
    const char* mp_orders_path
) {
    std::vector<std::vector<int> > mp_orders;
    std::ifstream f(mp_orders_path);
    if (!f) return mp_orders;
    std::string line;
    while (std::getline(f, line)) {
        std::vector<int> indices;
        std::istringstream iss(line);
        std::string token;
        while (iss >> token) {
            char* endp = nullptr;
            long id = strtol(token.c_str(), &endp, 10);
            if (token.c_str() == endp) continue;
            indices.push_back(static_cast<int>(id));
        }
        mp_orders.push_back(std::move(indices));
    }
    return mp_orders;
}

static void write_binary_matrix(const std::string& path, int32_t n, const std::vector<int32_t>& matrix) {
    std::ofstream file(path, std::ios::binary);
    if (!file) {
        std::cerr << "Cannot create binary file: " << path << std::endl;
        return;
    }
    file.write(reinterpret_cast<const char*>(&n), sizeof(int32_t));
    file.write(reinterpret_cast<const char*>(&n), sizeof(int32_t));
    file.write(reinterpret_cast<const char*>(matrix.data()), static_cast<std::streamsize>(matrix.size() * sizeof(int32_t)));
}

int main(int argc, char* argv[]) {
    if (argc != 4) {
        std::cerr << "Usage: " << argv[0] << " <order_distances.bin> <micropolygon_orders.txt> <output_prefix>" << std::endl;
        std::cerr << "Creates: <output_prefix>_{min,max,first,last,avg}.bin" << std::endl;
        return 1;
    }

    const char* order_bin = argv[1];
    const char* mp_orders_path = argv[2];
    std::string out_prefix = argv[3];

    MappedOrderMatrix order_matrix;
    if (!order_matrix.open_file(order_bin)) {
        std::cerr << "Failed to open order distance matrix: " << order_bin << std::endl;
        return 1;
    }

    auto mp_orders = load_micropolygon_orders(mp_orders_path);
    if (mp_orders.empty()) {
        std::cerr << "No micropolygon orders loaded: " << mp_orders_path << std::endl;
        return 1;
    }

    const int32_t n = static_cast<int32_t>(mp_orders.size());

    std::vector<int32_t> min_mat(static_cast<size_t>(n) * n, std::numeric_limits<int32_t>::max());
    std::vector<int32_t> max_mat(static_cast<size_t>(n) * n, std::numeric_limits<int32_t>::min());
    std::vector<int32_t> first_mat(static_cast<size_t>(n) * n, 0);
    std::vector<int32_t> last_mat(static_cast<size_t>(n) * n, 0);
    std::vector<int32_t> avg_mat(static_cast<size_t>(n) * n, std::numeric_limits<int32_t>::max());

    auto set_diag_zero = [&](std::vector<int32_t>& m) {
        for (int32_t i = 0; i < n; ++i) m[static_cast<size_t>(i) * n + i] = 0;
    };
    set_diag_zero(min_mat);
    set_diag_zero(max_mat);
    set_diag_zero(first_mat);
    set_diag_zero(last_mat);
    set_diag_zero(avg_mat);

    auto compute_agg = [&](const std::vector<int>& a, const std::vector<int>& b,
                           int32_t& min_v, int32_t& max_v, int32_t& first_v, int32_t& last_v, int32_t& avg_v) {
        long long sum = 0;
        long long cnt = 0;

        if (!a.empty() && !b.empty()) {
            first_v = order_matrix.get(a.front(), b.front());
            last_v = order_matrix.get(a.back(), b.back());
        }

        for (int ai : a) {
            for (int bj : b) {
                int32_t d = order_matrix.get(ai, bj);
                if (d < min_v) min_v = d;
                if (d > max_v) max_v = d;
                sum += d;
                cnt++;
            }
        }
        if (cnt > 0) avg_v = static_cast<int32_t>((sum + cnt / 2) / cnt);
    };

    for (int32_t i = 0; i < n; ++i) {
        if (i % 100 == 0) std::cout << "Processing node " << i << "/" << n << std::endl;
        for (int32_t j = 0; j < n; ++j) {
            if (i == j) continue;
            const std::vector<int>& a = mp_orders[static_cast<size_t>(i)];
            const std::vector<int>& b = mp_orders[static_cast<size_t>(j)];

            int32_t min_v = std::numeric_limits<int32_t>::max();
            int32_t max_v = std::numeric_limits<int32_t>::min();
            int32_t first_v = 0;
            int32_t last_v = 0;
            int32_t avg_v = std::numeric_limits<int32_t>::max();

            compute_agg(a, b, min_v, max_v, first_v, last_v, avg_v);

            size_t idx = static_cast<size_t>(i) * n + j;
            min_mat[idx] = min_v;
            max_mat[idx] = max_v;
            first_mat[idx] = first_v;
            last_mat[idx] = last_v;
            avg_mat[idx] = avg_v;
        }
    }

    write_binary_matrix(out_prefix + "_min.bin", n, min_mat);
    write_binary_matrix(out_prefix + "_max.bin", n, max_mat);
    write_binary_matrix(out_prefix + "_first.bin", n, first_mat);
    write_binary_matrix(out_prefix + "_last.bin", n, last_mat);
    write_binary_matrix(out_prefix + "_avg.bin", n, avg_mat);

    std::cout << "Wrote 5 micropolygon distance matrices with prefix: " << out_prefix << std::endl;
    return 0;
}

