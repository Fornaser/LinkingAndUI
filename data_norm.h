#ifndef DATA_NORM_H
#define DATA_NORM_H

typedef struct {
    double received_mbps;
    double sent_mbps;
    char server_host[128];
    char timestamp[64];
} APVReading;

int data_norm(double apv_received_mbps);
int normalize_data(double apv_received_mbps, double current_network_speed);
int read_apv_reading(APVReading *reading);

#endif
