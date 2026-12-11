"""Whether an email domain can receive mail, from its DNS records: a mail server (MX), or else an address (A/AAAA),
which mail servers also accept. Catches addresses that can never work (a made-up or mistyped domain) before an email
is sent to them, which would only bounce and hurt the sender's reputation."""

import dns.exception
import dns.resolver

TIMEOUT_SECONDS = 3


def accepts_mail(domain: str) -> bool | None:
    """True: the domain can receive mail. False: it doesn't exist, or says it takes no mail. None: the lookup failed
    (DNS slow or unreachable), so nothing can be concluded."""
    resolver = dns.resolver.Resolver()
    resolver.lifetime = TIMEOUT_SECONDS
    try:
        answer = resolver.resolve(domain, "MX")
        # A "null MX" (a single record pointing at ".") means the domain accepts no mail at all (RFC 7505)
        return not all(str(r.exchange) == "." for r in answer)
    except dns.resolver.NXDOMAIN:
        return False
    except dns.resolver.NoAnswer:
        pass  # no mail server record: mail goes to the domain's own address, if it has one
    except dns.exception.DNSException:
        return None
    for record in ("A", "AAAA"):
        try:
            resolver.resolve(domain, record)
            return True
        except dns.resolver.NoAnswer, dns.resolver.NXDOMAIN:
            continue
        except dns.exception.DNSException:
            return None
    return False
