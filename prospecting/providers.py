#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Provider capability registry (evidence-dated, no inferred capabilities).

Researched 2026-09-21. Gojiberry AI: YC P26, EU-hosted, real company.
Hosted MCP https://mcp.gojiberry.ai (Bearer API key, Claude-session-mediated).
REST API ext.gojiberry.ai (pipeline: agent -> list -> campaign).
Pro $99/mo (2 seats, 2 agents, 100 credits/mo); add-ons $59/$29.
Free trial exists (time-limited; no permanent free tier evidenced).
Review Mode exists (per-lead/message human approval).
LinkedIn access = founder credential login into THEIR account (ToS gray zone).
Key architecture truth: MCP is Claude-session-mediated. This factory's
Python processes hold no MCP session; the automatable path is REST + key.
"""

from __future__ import annotations

EVIDENCE_DATE = "2026-09-21"
SOURCES = {
    "mcp_setup": "https://help.gojiberry.ai/en/articles/14540015-using-the-gojiberry-mcp-server",
    "pricing": "https://help.gojiberry.ai/en/articles/12960396-gojiberry-pricing-explained",
    "linkedin_connect": "https://help.gojiberry.ai/en/articles/12953102-how-to-connect-your-linkedin-account-step-by-step",
    "api_docs": "https://ext.gojiberry.ai/documentation",
    "review_2026": "https://www.heyreach.io/blog/gojiberry-ai-review",
    "tos_analysis": "https://legalclarity.org/is-linkedin-automation-illegal-what-are-the-risks",
}

# capability -> record. SUPPORTED = provider-side reality (most need account).
CAPABILITIES = {
    "SEARCH": {"supported": True, "auth_required": "account+api key",
               "cost": "paid plan", "rate_limit": "credit-metered (100/mo Pro)",
               "data": "contacts by name/email/company/title/score/date",
               "automation": "LEVEL 2 via REST (with key)", "founder_gate": True},
    "PROFILE_LOOKUP": {"supported": True, "auth_required": "account+api key",
                       "cost": "paid plan", "rate_limit": "credit-metered",
                       "data": "contact detail view", "automation": "LEVEL 2 via REST",
                       "founder_gate": True},
    "COMPANY_LOOKUP": {"supported": True, "auth_required": "account+api key",
                       "cost": "paid plan", "rate_limit": "credit-metered",
                       "data": "company context via signals/lookalike",
                       "automation": "LEVEL 2 via REST", "founder_gate": True},
    "JOB_ROLE_SEARCH": {"supported": "PARTIAL", "auth_required": "account+api key",
                        "cost": "paid plan", "rate_limit": "credit-metered",
                        "data": "job-title targeting inside agents; no standalone jobs API evidenced",
                        "automation": "LEVEL 1", "founder_gate": True},
    "LEAD_FILTERING": {"supported": True, "auth_required": "account+api key",
                       "cost": "paid plan", "rate_limit": "credit-metered",
                       "data": "ICP + 30+ intent signals + lookalikes",
                       "automation": "LEVEL 2 via REST", "founder_gate": True},
    "EXPORT": {"supported": True, "auth_required": "account+api key",
               "cost": "paid plan", "rate_limit": "credit-metered",
               "data": "contacts API with filtering; CRM sync (HubSpot/Pipedrive)",
               "automation": "LEVEL 2 via REST", "founder_gate": True},
    "SAVED_SEARCH": {"supported": True, "auth_required": "account+api key",
                     "cost": "paid plan", "rate_limit": "included",
                     "data": "agents continuously source from signals/lookalikes",
                     "automation": "LEVEL 2 (provider-side)", "founder_gate": True},
    "MESSAGING": {"supported": True, "auth_required": "account+connected LinkedIn",
                  "cost": "paid plan", "rate_limit": "weekly caps, Review Mode available",
                  "data": "AI-generated LinkedIn messages",
                  "automation": "BLOCKED by default (factory policy)",
                  "founder_gate": True},
    "CONNECTION_REQUESTS": {"supported": True, "auth_required": "account+connected LinkedIn",
                            "cost": "paid plan", "rate_limit": "~100/week practitioner consensus",
                            "data": "invites via campaign steps",
                            "automation": "BLOCKED by default (factory policy)",
                            "founder_gate": True},
    "OUTREACH": {"supported": True, "auth_required": "account+connected LinkedIn",
                 "cost": "paid plan", "rate_limit": "launch hours/days + weekly caps",
                 "data": "campaign steps (invites, messages, emails)",
                 "automation": "BLOCKED by default (factory policy)",
                 "founder_gate": True},
    "CAMPAIGN_AUTOMATION": {"supported": True, "auth_required": "account+connected LinkedIn",
                            "cost": "paid plan", "rate_limit": "daily automatic runs",
                            "data": "full pipeline agent->list->campaign",
                            "automation": "BLOCKED by default (factory policy)",
                            "founder_gate": True},
    "WEBHOOKS": {"supported": True, "auth_required": "account+api key",
                 "cost": "paid plan", "rate_limit": "event-driven",
                 "data": "contact created/updated notifications (+optional signing secret)",
                 "automation": "LEVEL 2 via REST", "founder_gate": True},
    "EVENT_TRACKING": {"supported": True, "auth_required": "account+api key",
                       "cost": "paid plan", "rate_limit": "included",
                       "data": "Unibox inbox + Insights (leads/day, signals, reply status)",
                       "automation": "LEVEL 2 via REST", "founder_gate": True},
}

OUTREACH_AUTOMATION = "BLOCKED"

TERMS_RISK = {
    "level": "HIGH",
    "basis": "LinkedIn User Agreement s.8.2 bans bots/scrapers/automation; "
             "hiQ narrowed CFAA reach but breach-of-contract enforceable (2022); "
             "credential-login + proxy + auto-visit/invite/message is the "
             "prohibited pattern. Account restriction risk borne by founder.",
    "sources": [SOURCES["tos_analysis"]],
    "date": EVIDENCE_DATE,
}

COST = {"plan": "Pro $99/mo", "credits": "100/mo", "free_tier": "time-limited trial only",
        "founder_gate_required": True, "date": EVIDENCE_DATE,
        "source": SOURCES["pricing"]}


def capability_matrix() -> list:
    return [{"CAPABILITY": k, **v, "EVIDENCE_SOURCE": SOURCES["mcp_setup"],
             "EVIDENCE_DATE": EVIDENCE_DATE} for k, v in CAPABILITIES.items()]
