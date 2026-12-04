# LinkingAndUI
This repo is for the "linking" aspect. This program runs in C by default and hosts the client* (not server) from the IperfVision.swift app. The Linker obtains .json files from both the IperfVision app, and from our monitoring device/software (csi-monitor on the Intel AX210 PC, fetched over HTTP) --> interpolates the data -> sends the the UI display --> offers suggestions/fixes

================================
===================


How to connect:
1) First run the IperfVision app, connect the server (Apple Vision Pro) and client (the Mac/PC). 

2) You'll need your ip adress, (to get the ip go to settings -> wifi -> details -> scroll until you find ip adress (router not needed)

Note: The app outputs APV_reading.json at ~/Library/Containers/com.jacobbiehlpersonalteam.IperfVision/Data/Documents/. server_side displays its received_mbps, sent_mbps, server_host, and timestamp values. The diagnosis uses received_mbps. With MONITOR_URL set (step 3), the network speed comes from csi-monitor; without it, a fake network speed is generated randomly between 60% and 100% of that rate.

3)
Next: Run the server_side app (copy and paste into Terminal for ease (cmd + space -> Terminal -> Enter):

Paste:
cd "/Users/<your_user>/Documents/APV-iperf-main/readinglink"
cc -std=c11 -Wall -Wextra server_side.c data_norm.c check_connection.c -o server_side

Live data (csi-monitor running on the AX210 PC; get the PC's ip with `hostname -I` on the PC):
MONITOR_URL=http://<pc-ip>:8080/reading ./server_side

Fake data (no monitor PC):
./server_side

To check the Mac can reach the PC: curl http://<pc-ip>:8080/health

Live viewer (window with the channel usage graph and alerts):
python3 apv_viewer.py --monitor http://<pc-ip>:8080/reading
(Uses MONITOR_URL if it's set. Without a monitor it falls back to the placeholder usage from APV_reading.json; --demo shows fake data.)

4) 
Then: If you want to check the APV reading again, re-run this on the apv side, the APV_reading.json will update, and then the UI will update over time
Because of the limitation of the APV, you more than likely will need reopen the Vision Pro's serverside window app and click "start" again (but I cannot say for certain at the moment).
Next, you will click the client side start button, which will then generate a new reading. 

-------------------------

Notes/explaination:
The number we're currently using the client reports the rate it sent, and the server reports the rate it received. 
Those almost never match exactly, because the sender counts data handed to the network and the receiver counts data that actually arrived, 
over slightly different time windows.

What we're interested in from the APV is essentially "how good is my connection/speed", so we need to launch the *SERVER* side on the Vision Pro.
Vision Pro as server measures how fast data gets to it(its download speed). This is what we care about for streaming because Mac Virtual Display, and so on all push data toward the headset.

csi-monitor counts all traffic on the channel, including a running iperf test. To leave the test out, add the Mac's and Vision Pro's MAC addresses to exclude_macs in csi-monitor's config.ini.



-------------------------

the loop for the main server_side.c [so far]:

                        server_side.c 
                            |
                            v
                           main();  -->  initialization()
                                                |
                                                v
        ------------------------------->  check_connection()
       |                                               |
       |                                               |__(if there is)_____> initialization
       |                                                                             |
       |                                                                             v
       |                                                                          get_reading()   
       |                                                                                 |
       |                                                                                 v  
       |                                                                             data_norm  [does math for if we're experiencing "lag"]
       |                                                                                 |    
       |                                                                                 v               
       |                     |-------------------------------------------------------- display()                                               
       |       (if problem)  |                                                            ^  
       |                     |                                                            |
       |                     v                                                            |      
       -------- Diagnosis message on display [suggestion]                           update display
                             |                                                            ^        
                             |                                                            |
                             |____________________________________________________________|



below 50% → stable
50–75% → occasional spikes
above 75% → consistently overloaded
invalid/no connection → error



=======================================================================================================
=======================================================================================================


data_norm.c:
this takes two numbers over time

when the apv app is loaded on the Apple Vision Pro, it will collect a current amount of max badwidth the device and network can recieve (at the point of running & its current location in space),
 we will take in this number and store it for later. this variable will be called "APV_B".

Next, the monitoring PC (csi-monitor) is collecting data on the netowrk. From here we work out what the "average" that the network/channel can support. This number is dynamic,
it will change as time goes on. The badwith is split into width and amplitude. The width is how much traffic/flow the proticol can handle (wifi 4/5/6), and the 
amplitude how much traffic is on the network/channel. in practice, lets say a the wifi is rated for 1gbps, we really dont want to go over 50% of this or else we may
start to notice inturuptions during traffic spikes (which is bad for our purposes)

 csi-monitor will monitor the channel and give an average over 15 seconds (the "speed" field, in Mbps), compares it to the max that was determined by the APV, and we can make a report

the data_norm.c will do the math for taking in the data from the external devices, running the calculations, and then returning a number based on the scenarios below


Different scenarios:
      1) There is no problem and the feed demand is stable and not spiking or about the 50% mark
      2) if there are ocasional spikes, we may recommend that you remove unneeded devices/video feeds on the channel or move to a location with better connection
      3) if we are consistantly above the 50% mark, we may suggest that you either remove uneeded devices, lower video stream quality, etc
      4) no connection, report error that there is no conenction. 

these will then be sent back to display() where a window will give the live diagnosis (text in a window)



Contributers:
-Nickie Fornaser
-Christian Messam
-Greg B
