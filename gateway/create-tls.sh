#!/usr/bin/env bash
# Create one broker identity and optionally bind the hotspot listener.
set -euo pipefail
umask 077
cd "$(dirname "$0")"

if (( $# > 1 )); then
  echo 'usage: bash gateway/create-tls.sh [hotspot-ipv4]' >&2
  exit 2
fi
if (( $# )); then
  ip=$(python3 -c '
import ipaddress, sys
ip = ipaddress.IPv4Address(sys.argv[1])
if ip.is_unspecified or ip.is_loopback or ip.is_multicast or ip.is_reserved:
    sys.exit("Use the laptop hotspot IPv4 address, not a wildcard or loopback")
print(ip)' "$1")
fi

mkdir -p tls
chmod 700 tls
cd tls
if [[ ! -e broker.key && -e broker.crt ]]; then
  echo 'Broker certificate exists without its key; restore the key before continuing.' >&2
  exit 1
fi
if [[ ! -e broker.key ]]; then
  openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:2048 -out broker.key
fi
if [[ ! -e broker.crt ]]; then
  openssl req -new -x509 -key broker.key -sha256 -days 3650 -subj '/CN=Fire Lab MQTT Broker' -out broker.crt
fi
if (( $# )); then
  tmp=$(mktemp ./hotspot.XXXXXXXX)
  trap 'rm -f "$tmp"' EXIT
  printf '%s\n' "listener 8883 $ip" 'certfile gateway/tls/broker.crt' \
    'keyfile gateway/tls/broker.key' 'tls_version tlsv1.2' > "$tmp"
  mv "$tmp" hotspot.conf
fi
