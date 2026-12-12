#!/bin/ksh
# Read-only snapshots, redirected into files by the computer's SSH client.
# No tracing activation, process dumps, mount changes or vehicle writes.
PATH=${PATH:-/proc/boot:/bin:/usr/bin:/usr/sbin:/sbin}:/mnt/app/armle/bin:/mnt/app/armle/usr/bin:/mnt/app/armle/usr/sbin
export PATH
echo '=== TIME ==='
date
echo '=== SYSTEM ==='
uname -a
echo '=== VERSION ==='
cat /mnt/app/version_info.txt /mnt/app/img_ver.txt
echo '=== NETWORK ==='
ifconfig -a
netstat -an
echo '=== PROCESSES ==='
pidin ar
echo '=== LOAD PATHS ==='
ls -l /mnt/app/eso/lib/libairplay.so /mnt/app/eso/bin/apps/dio_manager /mnt/app/eso/bin/servicemgrmibhigh /mnt/app/eso/bin/servicemgrmibhigh0
cat /mnt/app/eso/bin/runHMI.sh /mnt/app/eso/hmi/lsd/lsd.sh /mnt/app/eso/hmi/lsd/production/lsd_production.sh
ls -l /mnt/app/eso/hmi/lsd/jars
echo '=== CARPLAY CONFIG ==='
ls -l /etc/eso/production/pss
echo '=== SCREEN ==='
ls -l /dev/screen
echo '=== SLOG ==='
sloginfo
