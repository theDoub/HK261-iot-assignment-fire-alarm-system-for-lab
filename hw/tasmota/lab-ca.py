"""Emit one BearSSL trust anchor from the provisioned public lab root."""
import sys
from datetime import datetime, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import rsa

pem = Path(sys.argv[1]).read_bytes().strip()
if (not pem.startswith(b"-----BEGIN CERTIFICATE-----") or
        not pem.endswith(b"-----END CERTIFICATE-----") or pem.count(b"-----BEGIN") != 1):
    sys.exit("Expected a single public PEM CA certificate")
ca = x509.load_pem_x509_certificate(pem)
key = ca.public_key()
if not isinstance(key, rsa.RSAPublicKey) or key.key_size != 2048:
    sys.exit("Expected an RSA-2048 lab CA")
if not ca.extensions.get_extension_for_class(x509.BasicConstraints).value.ca:
    sys.exit("Expected a CA certificate")
ca.verify_directly_issued_by(ca)
if not ca.not_valid_before_utc <= datetime.now(timezone.utc) <= ca.not_valid_after_utc:
    sys.exit("Lab CA is outside its validity period")

numbers = key.public_numbers()
for name, data in (("DN", ca.subject.public_bytes()), ("N", numbers.n.to_bytes(256, "big")),
                   ("E", numbers.e.to_bytes((numbers.e.bit_length() + 7) // 8, "big"))):
    print(f"static const unsigned char Lab{name}[] = {{{','.join(map(str, data))}}};")
print("""static const br_x509_trust_anchor LabCA = {
  {(unsigned char *)LabDN, sizeof LabDN}, BR_X509_TA_CA,
  {BR_KEYTYPE_RSA, {.rsa = {(unsigned char *)LabN, sizeof LabN,
                           (unsigned char *)LabE, sizeof LabE}}}
};""")
