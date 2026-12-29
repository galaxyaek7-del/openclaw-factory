"""Gumroad category for a product, by plain keyword rules (2026-10-31).

Gumroad Discover finds products by category; a listing created without one is
filed under "Other", which buyers do not browse (67 of 112 live listings were
there on 2026-10-31). Used by the publisher at creation and by
scripts/apply_discoverability_20261031.py for existing listings.

Only categories this account already used on a live listing are offered; their
ids were read from the live catalog on 2026-10-31 (OBSERVED). A product no rule
fits gets no category (it stays in Other) rather than a guess.
"""
import re

# label -> taxonomy_id, read from live listings on 2026-10-31
OBSERVED = {"Resources": 174, "Email": 166, "Management & Leadership": 170, "Accounting": 162,
            "Social Media": 167, "Networking, Careers & Jobs": 169, "Real Estate": 171,
            "Security & Compliance": 351}

# (label, keywords); first match wins, most specific first. A None label means:
# deliberately left in Other.
RULES = [
    # this account uses no personal-finance category; a household budget filed under
    # business Accounting would mislead
    (None, r"\b(wedding|roommate|sinking fund|emergency fund|zero-based|debt payoff|household|personal finance)\b"),
    # Gumroad's "Security & Compliance" sits under software development/cybersecurity:
    # only data-protection and security topics belong there
    ("Security & Compliance", r"\b(gdpr|dsar|pci|cyber|security|privacy|data protection|ai act|ai literacy)\b"),
    ("Real Estate", r"\b(rent|rental|landlord|tenant|mortgage|home buy|homebuyer|property|real estate|deposit|"
                    r"renovation|refinance|section 8|eviction)\b"),
    ("Accounting", r"\b(tax|invoice|bookkeeping|cash flow|cashflow|accounting|vat|reconciliation|profit|budget|"
                   r"break-even|breakeven|payment|job costing|wip schedule|over/under billing)\b"),
    ("Networking, Careers & Jobs", r"\b(cv|resume|job|career|interview|ats)\b"),
    ("Management & Leadership", r"\b(pto|leave|employee|staff|shift|labor|hiring|team|hr|meeting)\b"),
    ("Email", r"\b(email|newsletter)\b"),
    ("Social Media", r"\b(social media|instagram|tiktok|pinterest|linkedin)\b"),
    ("Resources", r"\b(freelance|freelancer|startup|founder|saas|pricing|small business|seller|etsy|shopify|client|"
                  r"consult|agency|membership|subscription|event|safe|compliance|regulation|cottage food|eudr|"
                  r"green claims|toy safety|cosmetics|weee|handbook|inventory|restaurant|salon|clinic|dental|"
                  r"returns|food truck|fleet)\b"),
]


def choose_category(name, tags=(), taxonomies=None):
    """(label, taxonomy_id) for a product, or (None, None) to leave it in Other."""
    taxonomies = OBSERVED if taxonomies is None else taxonomies
    text = " ".join([name or ""] + list(tags or [])).lower()
    for label, pattern in RULES:
        if re.search(pattern, text):
            if label is None:
                return None, None
            if label in taxonomies:
                return label, taxonomies[label]
    return None, None
