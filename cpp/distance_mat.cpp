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
#include <climits>
#include <cstdint>
#include <cstring>

struct Order {
    int id;
    double lat, lon;
    long long mp_id;
};

class OrderDistanceMatrix {
private:
    std::vector<std::vector<int32_t> > distances;
    std::unordered_map<int, int> id_to_index;
    std::vector<int> order_ids;
    int num_locations;
    
public:
    void initialize(const std::vector<int>& order_ids_input) {
        num_locations = static_cast<int>(order_ids_input.size());
        distances.resize(num_locations);
        for (int i = 0; i < num_locations; ++i) {
            distances[i].resize(num_locations, std::numeric_limits<int32_t>::max());
            distances[i][i] = 0;
        }
        for (size_t i = 0; i < order_ids_input.size(); ++i) {
            int order_id = order_ids_input[i];
            int index = static_cast<int>(i);
            order_ids.push_back(order_id);
            id_to_index[order_id] = index;
        }
        std::cout << "Initialized distance matrix: " << num_locations << "x" << num_locations
                  << " (" << (static_cast<long long>(num_locations) * num_locations * 4) / (1024*1024) << " MB)" << std::endl;
        std::cout << "Warehouse at index 0, " << (num_locations - 1) << " orders at indices 1+" << std::endl;
    }
    
    void load_distances_from_mmap(const char* filename) {
        int fd = open(filename, O_RDONLY);
        if (fd == -1) {
            std::cerr << "Cannot open file: " << filename << std::endl;
            return;
        }
        
        struct stat sb;
        if (fstat(fd, &sb) == -1) {
            close(fd);
            return;
        }
        
        const char* data = (const char*)mmap(nullptr, sb.st_size, PROT_READ, MAP_PRIVATE, fd, 0);
        if (data == MAP_FAILED) {
            close(fd);
            return;
        }
        
        const char* ptr = data;
        const char* end = data + sb.st_size;
        
        std::cout << "Loading distances from memory mapped file..." << std::endl;
        long long count = 0;
        long long loaded_distances = 0;
        
        while (ptr < end) {
            // Find start of object
            const char* from_start = strstr(ptr, "\"from\":");
            if (!from_start || from_start >= end) break;
            
            from_start += 7; // skip "from":
            int from = strtol(from_start, nullptr, 10);
            
            const char* to_start = strstr(from_start, "\"to\":");
            if (!to_start || to_start >= end) break;
            
            to_start += 5; // skip "to":
            int to = strtol(to_start, nullptr, 10);
            
            const char* dist_start = strstr(to_start, "\"dist\":");
            if (!dist_start || dist_start >= end) break;
            
            dist_start += 7; // skip "dist":
            int32_t dist = strtol(dist_start, nullptr, 10);
            
            // Map to indices and store in matrix
            std::unordered_map<int, int>::iterator from_it = id_to_index.find(from);
            std::unordered_map<int, int>::iterator to_it = id_to_index.find(to);
            
            if (from_it != id_to_index.end() && to_it != id_to_index.end()) {
                int from_idx = from_it->second;
                int to_idx = to_it->second;
                distances[from_idx][to_idx] = dist;
                // distances[to_idx][from_idx] = dist; // Symmetric
                loaded_distances++;
            }
            
            count++;
            if (count % 5000000 == 0) {
                std::cout << "Processed " << count << " entries, loaded " << loaded_distances << " distances..." << std::endl;
            }
            
            // Move to next line
            ptr = strchr(dist_start, '\n');
            if (!ptr) break;
            ptr++;
        }
        
        std::cout << "Finished loading: processed " << count << " entries, loaded " << loaded_distances << " distances" << std::endl;
        
        munmap((void*)data, sb.st_size);
        close(fd);
    }
    
    void save_binary_matrix(const std::string& filename) {
        std::ofstream file(filename, std::ios::binary);
        if (!file) {
            std::cerr << "Cannot create binary file: " << filename << std::endl;
            return;
        }
        
        std::cout << "Writing binary matrix to " << filename << "..." << std::endl;
        
        // Write header: dimensions only (no order IDs section)
        int32_t rows = num_locations;
        int32_t cols = num_locations;
        file.write(reinterpret_cast<const char*>(&rows), sizeof(int32_t));
        file.write(reinterpret_cast<const char*>(&cols), sizeof(int32_t));
        
        // Write matrix data in row-major order
        for (int i = 0; i < num_locations; ++i) {
            file.write(reinterpret_cast<const char*>(distances[i].data()), 
                      num_locations * sizeof(int32_t));
            
            if ((i + 1) % 100 == 0) {
                std::cout << "Written " << (i + 1) << "/" << num_locations << " rows..." << std::endl;
            }
        }
        
        file.close();
        
        long long file_size = static_cast<long long>(rows) * cols * sizeof(int32_t) + 
                             2 * sizeof(int32_t);
        std::cout << "Binary matrix (" << rows << "x" << cols << ") written successfully" << std::endl;
        std::cout << "File size: " << file_size / (1024*1024) << " MB" << std::endl;
    }
    
    int get_num_locations() const { return num_locations; }
    const std::vector<int>& get_order_ids() const { return order_ids; }
};

std::vector<int> load_order_ids_from_map(const char* filename) {
    std::ifstream file(filename);
    if (!file) {
        std::cerr << "Cannot open order id map file: " << filename << std::endl;
        return std::vector<int>();
    }
    std::vector<int> ids;
    std::string line;
    while (std::getline(file, line)) {
        const char* start = line.c_str();
        char* endptr = nullptr;
        long val = strtol(start, &endptr, 10);
        if (start != endptr) {
            ids.push_back(static_cast<int>(val));
        }
    }
    return ids;
}

int main(int argc, char* argv[]) {
    if (argc != 4) {
        std::cerr << "Usage: " << argv[0] << " <order_id_map.txt> <durations.json> <output_file.bin>" << std::endl;
        std::cerr << "Example: " << argv[0] << " data/processed/order_id_map.txt data/durations.json order_distances.bin" << std::endl;
        return 1;
    }
    
    std::cout << "🔄 Order-to-Order Distance Matrix Generator" << std::endl;
    std::cout << "===========================================" << std::endl;
    
    std::vector<int> order_ids = load_order_ids_from_map(argv[1]);
    if (order_ids.empty()) {
        std::cerr << "❌ No order IDs loaded" << std::endl;
        return 1;
    }
    
    std::cout << "📊 Loaded " << order_ids.size() << " order IDs from map" << std::endl;
    
    OrderDistanceMatrix matrix;
    matrix.initialize(order_ids);
    
    matrix.load_distances_from_mmap(argv[2]);
    matrix.save_binary_matrix(argv[3]);
    
    std::cout << "✅ Order distance matrix generation completed!" << std::endl;
    std::cout << "📁 Output: " << argv[3] << std::endl;
    
    return 0;
}