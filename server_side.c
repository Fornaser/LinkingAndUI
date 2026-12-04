#include <stdio.h>
#include <stdlib.h>

#include "check_connection.h"
#include "data_norm.h"



// Generate test network-speed data; APV readings come from the Vision Pro app.
static void generate_fake_network_data(void) {
	const char *monitor_url = getenv("MONITOR_URL");
	if (monitor_url != NULL && monitor_url[0] != '\0') {
		printf("Using live monitor: %s\n", monitor_url);
		return;
	}
#ifdef _WIN32
    int network_status = system("gcc -Wall -Wextra -std=c11 -o FAKE_speed_gen.exe FAKE_speed_gen.c data_norm.c && FAKE_speed_gen.exe");
#else
    int network_status = system("gcc -Wall -Wextra -std=c11 -o FAKE_speed_gen FAKE_speed_gen.c data_norm.c && ./FAKE_speed_gen");
#endif

    if (network_status != 0) {
        printf("Warning: fake network data generation did not complete successfully.\n");
    }
}

void leaveMainLoop(void){
	//check again and free all then leave
	exit(0);
}

int resetLoop(void){
	//in the event of a bug, clicking r should 
	// 1) wipe the current display  2) Restablish connection to APV and RP 3) redraw

	// code here: calls and do the resetting 

	//then prints visual confirmation
	printf("\n- Reset Complete -\n");
	
	return 0;
}

void initialization(void)
{
	// Check the connection to the APV before reading its measurements.
	if (!check_connection()) {
		printf("Error: no APV connection available.\n");
		return;
	}

	APVReading reading;
	if (read_apv_reading(&reading) != 0) {
		printf("Error: could not read the current APV measurements.\n");
		return;
	}

	printf("\n========== APV Reading ==========\n");
	printf("  Received by Vision Pro : %10.2f Mbps\n", reading.received_mbps);
	printf("  Sent by laptop         : %10.2f Mbps\n", reading.sent_mbps);
	printf("  Server host            : %s\n", reading.server_host);
	printf("  Timestamp              : %s\n", reading.timestamp);
	printf("==================================\n");

	printf("\n---------- Network Test ----------\n");
	fflush(stdout);
	generate_fake_network_data();

	printf("\n---------- Diagnosis ------------\n");
	data_norm(reading.received_mbps);
}

void display(void){
	printf("\nMonitor ready. Press 'r' to refresh or 'q' to quit.\n");
}

void keyboard(unsigned char key){
	if (key == 'q'){
		leaveMainLoop();
	}
	else if (key == 'r'){
		resetLoop();
		initialization();
		display();
	}
}

void usage(void)
{
	printf("\nCommands:  r = refresh readings    q = quit\n");
}

int main(int argc, char **argv)
{
	(void)argc;
	(void)argv;

	printf("Starting server side diagnostic monitor...\n");
	initialization();
	display();
	usage();

	while (1) {
		char input;
		printf("\n> ");
		if (scanf(" %c", &input) != 1) {
			while (getchar() != '\n') {
			}
			continue;
		}

		keyboard(input);
	}

	return 0;
}