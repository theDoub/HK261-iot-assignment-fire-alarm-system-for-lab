#!/usr/bin/env bash
# One lab CA for one laptop. Issue only the broker leaf, then discard the CA key.
set -euo pipefail
umask 077
cd "$(dirname "$0")"

if (( $# > 1 )); then
  echo 'usage: bash gateway/create-tls.sh [hotspot-ipv4]' >&2
  exit 2
fi
san='DNS:localhost,IP:127.0.0.1'
if (( $# )); then
  ip=$(python3 -c '
import ipaddress, sys
ip = ipaddress.IPv4Address(sys.argv[1])
if ip.is_unspecified or ip.is_loopback or ip.is_multicast or ip.is_reserved:
    sys.exit("Use the laptop hotspot IPv4 address, not a wildcard or loopback")
print(ip)' "$1")
  # Include a DNS entry for embedded clients that match the numeric host as text.
  san+=",IP:$ip,DNS:$ip"
fi

mkdir tls || { echo 'Cannot create gateway/tls; never overwrite an existing identity.' >&2; exit 1; }
cd tls
trap 'rm -f ca.key broker.csr broker.ext' EXIT
openssl req -x509 -newkey rsa:2048 -noenc -sha256 -days 3650 -subj '/CN=Fire Lab MQTT CA' \
  -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign,cRLSign' \
  -addext 'subjectKeyIdentifier=hash' -keyout ca.key -out ca.crt
openssl req -newkey rsa:2048 -noenc -subj '/CN=localhost' -keyout broker.key -out broker.csr
printf '%s\n' 'basicConstraints=critical,CA:FALSE' 'keyUsage=critical,digitalSignature,keyEncipherment' \
  'subjectKeyIdentifier=hash' 'authorityKeyIdentifier=keyid:always' \
  'extendedKeyUsage=serverAuth' "subjectAltName=$san" > broker.ext
openssl x509 -req -in broker.csr -CA ca.crt -CAkey ca.key -days 365 -sha256 \
  -extfile broker.ext -out broker.crt
openssl verify -x509_strict -CAfile ca.crt -purpose sslserver -verify_ip 127.0.0.1 broker.crt
if (( $# )); then
  openssl verify -CAfile ca.crt -purpose sslserver -verify_ip "$ip" broker.crt
  printf '%s\n' "listener 8883 $ip" 'certfile gateway/tls/broker.crt' \
    'keyfile gateway/tls/broker.key' 'tls_version tlsv1.2' > hotspot.tmp
  mv hotspot.tmp hotspot.conf
fi
