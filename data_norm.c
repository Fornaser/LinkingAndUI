#define _POSIX_C_SOURCE 200809L  /* popen/pclose under -std=c11 */

#include "data_norm.h"

#include <ctype.h>
#include <errno.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define DATA_NORM_OK 0
#define DATA_NORM_SPIKE 1
#define DATA_NORM_OVERLOADED 2
#define DATA_NORM_NO_CONNECTION 3

static int read_apv_json(char *buffer, size_t buffer_size) {
    const char *home = getenv("HOME");
    if (home == NULL || home[0] == '\0') {
        fprintf(stderr, "Could not determine the home directory for APV_reading.json.\n");
        return -1;
    }

    char apv_path[4096];
    int path_length = snprintf(
        apv_path,
        sizeof(apv_path),
        "%s/Library/Containers/com.jacobbiehlpersonalteam.IperfVision/Data/Documents/APV_reading.json",
        home);
    if (path_length < 0 || (size_t)path_length >= sizeof(apv_path)) {
        fprintf(stderr, "APV_reading.json path is too long.\n");
        return -1;
    }

    FILE *fp = fopen(apv_path, "r");
    if (fp == NULL) {
        perror(apv_path);
        return -1;
    }

    size_t bytes_read = fread(buffer, 1, buffer_size - 1, fp);
    if (ferror(fp)) {
        perror(apv_path);
        fclose(fp);
        return -1;
    }
    if (bytes_read == buffer_size - 1 && fgetc(fp) != EOF) {
        fprintf(stderr, "APV_reading.json is too large to read.\n");
        fclose(fp);
        return -1;
    }

    buffer[bytes_read] = '\0';
    fclose(fp);
    return 0;
}

static const char *find_json_value(const char *json, const char *key) {
    char target[64];
    int target_length = snprintf(target, sizeof(target), "\"%s\"", key);
    if (target_length < 0 || (size_t)target_length >= sizeof(target)) {
        fprintf(stderr, "JSON key is too long: %s\n", key);
        return NULL;
    }

    const char *match = strstr(json, target);
    if (match == NULL) {
        fprintf(stderr, "Could not find JSON key '%s'.\n", key);
        return NULL;
    }

    const char *value = strchr(match + (size_t)target_length, ':');
    if (value == NULL) {
        fprintf(stderr, "Malformed JSON value for key '%s'.\n", key);
        return NULL;
    }

    value++;
    while (isspace((unsigned char)*value)) {
        value++;
    }
    return value;
}

static int parse_json_number(const char *json, const char *key, double *result) {
    const char *value = find_json_value(json, key);
    if (value == NULL) {
        return -1;
    }

    errno = 0;
    char *end = NULL;
    double parsed = strtod(value, &end);
    if (end == value || errno == ERANGE || !isfinite(parsed)) {
        fprintf(stderr, "Could not parse numeric value for '%s'.\n", key);
        return -1;
    }

    while (isspace((unsigned char)*end)) {
        end++;
    }
    if (*end != ',' && *end != '}') {
        fprintf(stderr, "Malformed numeric value for '%s'.\n", key);
        return -1;
    }

    *result = parsed;
    return 0;
}

static int parse_json_string(const char *json, const char *key, char *result, size_t result_size) {
    const char *value = find_json_value(json, key);
    if (value == NULL) {
        return -1;
    }
    if (*value != '"') {
        fprintf(stderr, "Expected a string value for '%s'.\n", key);
        return -1;
    }

    value++;
    size_t length = 0;
    while (value[length] != '\0' && value[length] != '"') {
        if (value[length] == '\\') {
            fprintf(stderr, "Escaped characters are not supported in APV field '%s'.\n", key);
            return -1;
        }
        length++;
    }
    if (value[length] != '"' || length == 0 || length >= result_size) {
        fprintf(stderr, "Invalid or oversized string value for '%s'.\n", key);
        return -1;
    }

    memcpy(result, value, length);
    result[length] = '\0';
    return 0;
}

int read_apv_reading(APVReading *reading) {
    if (reading == NULL) {
        fprintf(stderr, "APV reading output must not be null.\n");
        return -1;
    }

    char json[1024];
    if (read_apv_json(json, sizeof(json)) != 0 ||
        parse_json_number(json, "received_mbps", &reading->received_mbps) != 0 ||
        parse_json_number(json, "sent_mbps", &reading->sent_mbps) != 0 ||
        parse_json_string(json, "server_host", reading->server_host, sizeof(reading->server_host)) != 0 ||
        parse_json_string(json, "timestamp", reading->timestamp, sizeof(reading->timestamp)) != 0) {
        return -1;
    }

    if (reading->received_mbps <= 0.0 || reading->sent_mbps <= 0.0) {
        fprintf(stderr, "APV_reading.json contains a non-positive speed value.\n");
        return -1;
    }

    return 0;
}

int normalize_data(double apv_received_mbps, double current_network_speed) {
    if (apv_received_mbps <= 0.0 || current_network_speed <= 0.0) {
        printf("Error: No connection or invalid reading.\n");
        return DATA_NORM_NO_CONNECTION;
    }

    double percent_used = (current_network_speed / apv_received_mbps) * 100.0;

    if (percent_used < 50.0) {
        printf("Diagnosis: Stable connection. %0.1f%% of APV received capacity is in use; no issue detected.\n",
               percent_used);
        return DATA_NORM_OK;
    }

    if (percent_used < 75.0) {
        printf("Diagnosis: Occasional spikes detected. %0.1f%% of APV received capacity is in use; remove unneeded devices or move to a stronger connection.\n",
               percent_used);
        return DATA_NORM_SPIKE;
    }

    printf("Diagnosis: Bandwidth is consistently above the 50%% threshold. %0.1f%% of APV received capacity is in use; lower video quality or remove extra devices.\n",
           percent_used);
    return DATA_NORM_OVERLOADED;
}

/*
 * Network reading source:
 *   MONITOR_URL set   -> fetch live JSON from the csi-monitor PC with curl,
 *                        e.g. MONITOR_URL=http://192.168.1.50:8080/reading
 *   MONITOR_URL unset -> read FAKE_data_stream.json (previous behavior)
 */
static int read_network_json(char *buffer, size_t buffer_size) {
    const char *url = getenv("MONITOR_URL");
    int from_monitor = (url != NULL && url[0] != '\0');
    FILE *fp;

    if (from_monitor) {
        for (const char *c = url; *c != '\0'; c++) {
            if (!isalnum((unsigned char)*c) && strchr(":/._-", *c) == NULL) {
                fprintf(stderr, "MONITOR_URL contains unsupported characters.\n");
                return -1;
            }
        }
        char command[512];
        int length = snprintf(command, sizeof(command), "curl -s -f --max-time 3 '%s'", url);
        if (length < 0 || (size_t)length >= sizeof(command)) {
            fprintf(stderr, "MONITOR_URL is too long.\n");
            return -1;
        }
        fp = popen(command, "r");
    } else {
        fp = fopen("FAKE_data_stream.json", "r");
    }
    if (fp == NULL) {
        perror(from_monitor ? "curl" : "FAKE_data_stream.json");
        return -1;
    }

    size_t bytes_read = fread(buffer, 1, buffer_size - 1, fp);
    buffer[bytes_read] = '\0';
    int close_status = from_monitor ? pclose(fp) : fclose(fp);
    if (close_status != 0 || bytes_read == 0) {
        fprintf(stderr, "Could not read network data from %s.\n",
                from_monitor ? url : "FAKE_data_stream.json");
        return -1;
    }
    return 0;
}

int data_norm(double apv_received_mbps) {
    double current_network_speed = -1.0;
    char network_json[8192];
    if (read_network_json(network_json, sizeof(network_json)) != 0) {
        return DATA_NORM_NO_CONNECTION;
    }

    /* Live monitor readings carry a status; the fake file does not. */
    if (strstr(network_json, "\"status\"") != NULL) {
        char status[32];
        if (parse_json_string(network_json, "status", status, sizeof(status)) == 0 &&
            strcmp(status, "ok") != 0) {
            printf("Monitor status: %s\n", status);
        }
    }

    if (parse_json_number(network_json, "speed", &current_network_speed) != 0) {
        return DATA_NORM_NO_CONNECTION;
    }

    if (apv_received_mbps <= 0.0 || current_network_speed <= 0.0) {
        printf("Error: no valid APV or network speed data is available.\n");
        return DATA_NORM_NO_CONNECTION;
    }

    return normalize_data(apv_received_mbps, current_network_speed);
}
