cmake_minimum_required(VERSION 3.16)
project(vrp_solver CXX)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Compiler-specific optimizations
if(CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
    set(CMAKE_CXX_FLAGS_RELEASE "-O3 -DNDEBUG -march=native -mtune=native")
    set(CMAKE_CXX_FLAGS_DEBUG "-O0 -g -Wall -Wextra")
elseif(MSVC)
    set(CMAKE_CXX_FLAGS_RELEASE "/O2 /DNDEBUG")
    set(CMAKE_CXX_FLAGS_DEBUG "/Od /Zi /Wall")
endif()

# Set default build type to Release
if(NOT CMAKE_BUILD_TYPE)
    set(CMAKE_BUILD_TYPE Release)
endif()

# Find nlohmann/json
find_package(nlohmann_json QUIET)

if(NOT nlohmann_json_FOUND)
    # Try to find it via pkg-config
    find_package(PkgConfig)
    if(PkgConfig_FOUND)
        pkg_check_modules(nlohmann_json QUIET nlohmann_json)
    endif()
    
    # If still not found, use FetchContent
    if(NOT nlohmann_json_FOUND)
        include(FetchContent)
        FetchContent_Declare(
            nlohmann_json
            URL https://github.com/nlohmann/json/releases/download/v3.11.3/json.tar.xz
            URL_HASH SHA256=d6c65aca6b1ed68e7a182f4757257b107ae403032760ed6ef121c9d55e81757d
        )
        FetchContent_MakeAvailable(nlohmann_json)
    endif()
endif()

# Create executable
add_executable(baseline_cpp baseline.cpp)

# Link libraries
if(TARGET nlohmann_json::nlohmann_json)
    target_link_libraries(baseline_cpp PRIVATE nlohmann_json::nlohmann_json)
else()
    target_include_directories(baseline_cpp PRIVATE ${nlohmann_json_INCLUDE_DIRS})
endif()

# Threading support (might be needed for some optimizations)
find_package(Threads REQUIRED)
target_link_libraries(baseline_cpp PRIVATE Threads::Threads)

# Install target
install(TARGETS baseline_cpp DESTINATION bin)

# Print build info
message(STATUS "Build type: ${CMAKE_BUILD_TYPE}")
message(STATUS "C++ flags: ${CMAKE_CXX_FLAGS}")
message(STATUS "C++ compiler: ${CMAKE_CXX_COMPILER_ID}")