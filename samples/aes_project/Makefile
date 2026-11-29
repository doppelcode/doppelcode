# Falcon link self-test build
CC      ?= gcc
CFLAGS  ?= -std=c99 -Wall -Wextra -O2
INCLUDE := -Iinclude

SRCS := src/falcon_aes.c src/main.c
TARGET := falcon_selftest

all: $(TARGET)

$(TARGET): $(SRCS) include/falcon_aes.h
	$(CC) $(CFLAGS) $(INCLUDE) $(SRCS) -o $@

clean:
	rm -f $(TARGET) $(TARGET).exe

.PHONY: all clean
