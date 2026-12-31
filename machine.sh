#!/bin/bash
# The first thing a new machine runs, as root (from the plain Ubuntu, or from our image where most is there already).
# `cloud` fills in what stands in braces. First of all the stop that needs nothing else: this machine ends when it is switched off.
systemd-run --unit=money-gone --timer-property=AccuracySec=1s --on-active={seconds} systemctl poweroff
mkdir -p /opt/guard
exec > /opt/guard/log 2>&1
export HOME=/root
set -exE
trap 'touch /opt/guard/failed' ERR
hostnamectl set-hostname cloud
id explorer || useradd -m -d /home/josh -s /bin/bash explorer  # jobs name files by the paths they have on unit
H=/home/josh
mkdir -p $H/.ssh $H/explorer/scratch
rm -f $H/explorer/set-up /opt/guard/failed
echo '{guard}' | base64 -d > /opt/guard/guard.py
echo '{key}' > $H/.ssh/authorized_keys
echo {closes} > $H/explorer/closes
chown -R explorer:explorer $H/.ssh $H/explorer/closes; chown explorer:explorer $H $H/explorer $H/explorer/scratch; chmod 700 $H/.ssh
loginctl enable-linger explorer
cat > /etc/systemd/system/guard.service <<X
[Service]
ExecStart=python3 -I /opt/guard/guard.py explorer {idle} {closing}
Restart=always
RestartSec=5
[Install]
WantedBy=multi-user.target
X
systemctl daemon-reload
systemctl enable guard; systemctl restart guard
mount -o remount,size=80% /dev/shm
as() {{ runuser -u explorer -- env HOME=$H PATH=/nix/var/nix/profiles/default/bin:/usr/bin:/bin "$@"; }}
if [ ! -e /nix/var/nix/profiles/default/bin/nix ]; then
  curl -sL https://releases.nixos.org/nix/nix-{nix}/install > /opt/guard/nix-install
  sh /opt/guard/nix-install --daemon --yes --no-channel-add
  echo 'experimental-features = nix-command flakes' >> /etc/nix/nix.conf
  systemctl restart nix-daemon
  ln -sf /nix/var/nix/profiles/default/bin/nix /usr/local/bin/nix
fi
cd $H/explorer
[ -d queue/code ] || as git clone -q -o github {repo} queue/code
as git -C queue/code fetch -q github
as git -C queue/code checkout -qf github/main
# the tools for jobs, and what cargo downloads
as bash -c 'cd queue/code && tools/dev bash -c "cd core && cargo fetch -q"'
[ -z '{warm}' ] || as bash -c 'cd queue/code && tools/dev bash -c "cd core && CARGO_TARGET_DIR=/dev/shm/warm cargo build -q --release --bin explorer"; rm -rf /dev/shm/warm'
if [ -n '{warm}' ]; then  # this one is only for making the image: `cloud` calls clean last, and what's on the disk then is the image
  cat > /opt/guard/clean <<'X'
#!/bin/bash
set -x
systemctl disable guard
rm -rf /etc/sudoers.d/clean /etc/systemd/system/guard.service /home/josh/explorer/{{closes,set-up,scratch}} /home/josh/.bash_history
rm -rf /home/*/.ssh /root/.ssh /etc/ssh/ssh_host_* /tmp/* /var/tmp/*
cloud-init clean --logs --machine-id
systemctl stop rsyslog syslog.socket
journalctl --rotate; journalctl --vacuum-time=1s
find /var/log -type f -delete
rm -rf /opt/guard
sync
X
  chmod +x /opt/guard/clean
  echo 'explorer ALL=NOPASSWD: /opt/guard/clean' > /etc/sudoers.d/clean
fi
as touch set-up
