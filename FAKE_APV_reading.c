//DEPRICIATED --> Now uses the actual APV readings from IperfVision.swift

// fake value for the APV test. 

#include <stdio.h>
#include <stdlib.h>
#include <time.h>

int rand_range(int min, int max) {
    return min + rand() % (max - min + 1);
}

int write_speed_json(const char *path, int speed) {
    FILE *f = fopen(path, "w");
    if (!f) {
        perror("fopen");
        return -1;
    }
    int ok = fprintf(f, "{\n  \"APV_speed\": %d\n}\n", speed);
    fclose(f);
    return (ok < 0) ? -1 : 0;
}

int main(void) {
    unsigned int seed = (unsigned int)time(NULL) ^ (unsigned int)clock() ^ 0x5A5A5A5AU;
    srand(seed);

    int speed = rand_range(85, 150);

    if (write_speed_json("FAKE_APV_speed.json", speed) != 0) {
        fprintf(stderr, "Failed to write JSON\n");
        return 1;
    }

    printf("fake_APV_reading - speed: %d Mbps\n", speed);
    return 0;
}
