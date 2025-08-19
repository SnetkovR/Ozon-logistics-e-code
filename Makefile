CXX := g++
CXXFLAGS := -std=c++17 -O3 -march=native -mtune=native -DNDEBUG -Wall -Wextra
LDFLAGS := -pthread -lsqlite3

# Try to find nlohmann/json in common locations
NLOHMANN_PATHS := /usr/include /usr/local/include /opt/homebrew/include
NLOHMANN_FOUND := $(shell for path in $(NLOHMANN_PATHS); do \
    if [ -f "$$path/nlohmann/json.hpp" ]; then echo "$$path"; break; fi; done)

ifneq ($(NLOHMANN_FOUND),)
    CXXFLAGS += -I$(NLOHMANN_FOUND)
else
    $(warning nlohmann/json not found in standard locations, you may need to install it)
    $(warning Try: apt install nlohmann-json3-dev  OR  brew install nlohmann-json)
endif

TARGET := baseline_cpp
SOURCE := baseline.cpp

.PHONY: all clean debug install

all: $(TARGET)

$(TARGET): $(SOURCE)
	$(CXX) $(CXXFLAGS) $(SOURCE) -o $(TARGET) $(LDFLAGS)

debug: CXXFLAGS := -std=c++17 -O0 -g -Wall -Wextra
debug: $(TARGET)

clean:
	rm -f $(TARGET)

install: $(TARGET)
	cp $(TARGET) /usr/local/bin/

# Test build (compile only)
test-compile: $(SOURCE)
	$(CXX) $(CXXFLAGS) -c $(SOURCE) -o /dev/null

# Show compiler info
info:
	@echo "Compiler: $(CXX)"
	@echo "Flags: $(CXXFLAGS)"
	@echo "nlohmann/json: $(NLOHMANN_FOUND)"