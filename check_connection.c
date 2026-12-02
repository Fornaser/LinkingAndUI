// Esablishes and checks that the server is connected to the client APV.

#include "check_connection.h"

#include <stdio.h>

bool connection(void) {
    FILE *fp = fopen("FAKE_connection_reading.json", "r");
    if (fp == NULL) {
        perror("FAKE_connection_reading.json");
        return false;
    }

    int connected = 0;
    int scanned = fscanf(fp, "%d", &connected);
    fclose(fp);

    return scanned == 1 && connected == 1;
}

bool check_connection(void) {
    return connection();
}