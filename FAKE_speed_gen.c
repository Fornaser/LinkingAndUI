// Generates test network speed as a random percentage of the APV receive rate.

#include "data_norm.h"

#include <stdio.h>
#include <stdlib.h>

static int write_speed_json(const char *path, double speed) {
    FILE *f = fopen(path, "w");
    if (!f) {
        perror("fopen");
        return -1;
    }

    int ok = fprintf(f, "{\n  \"speed\": %.2f\n}\n", speed);
    fclose(f);
    return (ok < 0) ? -1 : 0;
}

int main(void) {
    APVReading reading;
    if (read_apv_reading(&reading) != 0) {
        fprintf(stderr, "Cannot generate fake speed without a valid APV reading.\n");
        return 1;
    }

    double percentage = 60.0 + (double)arc4random_uniform(40001) / 1000.0;
    double speed = reading.received_mbps * percentage / 100.0;

    if (write_speed_json("FAKE_data_stream.json", speed) != 0) {
        fprintf(stderr, "Failed to write JSON\n");
        return 1;
    }

    printf("fake_speed_gen: %.2f Mbps (%.1f%% of Vision Pro received rate)\n",
           speed,
           speed / reading.received_mbps * 100.0);
    return 0;
}
