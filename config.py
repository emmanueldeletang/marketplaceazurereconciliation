"""Runtime configuration for the Marketplace Reconciliation Agent demo.

Everything defaults to SIMULATION mode: no Azure, no SAP, no network.
Set DEMO_MODE=live and DOCUMENTDB_URI to run the same code against a real
Azure DocumentDB cluster (Marketplace and SAP calls stay simulated unless
SAP_LOGICAPP_URL is set).
"""
import os


class Config:
    # simulation | live
    MODE = os.getenv("DEMO_MODE", "simulation").lower()

    # Azure DocumentDB (MongoDB-compatible) - only used when MODE == "live"
    DOCUMENTDB_URI = os.getenv("DOCUMENTDB_URI", "")
    DOCUMENTDB_DB = os.getenv("DOCUMENTDB_DB", "mp_recon")

    # Optional Azure OpenAI (embeddings + explanations). Empty = local simulation.
    AZURE_OPENAI_ENDPOINT = os.getenv("AZURE_OPENAI_ENDPOINT", "")
    AZURE_OPENAI_API_KEY = os.getenv("AZURE_OPENAI_API_KEY", "")
    AZURE_OPENAI_API_VERSION = os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21")
    AZURE_OPENAI_EMBED_DEPLOYMENT = os.getenv("AZURE_OPENAI_EMBED_DEPLOYMENT", "text-embedding-3-small")
    AZURE_OPENAI_CHAT_DEPLOYMENT = os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-5.4")

    # Optional: HTTP trigger of a Logic App (Standard) that uses the SAP built-in
    # connector (Call BAPI / Send IDoc). Empty = SAP calls are simulated.
    SAP_LOGICAPP_URL = os.getenv("SAP_LOGICAPP_URL", "")

    # Business rules (illustrative values, to be agreed with Procurement)
    TOLERANCE_PCT = float(os.getenv("TOLERANCE_PCT", "2.0"))
    RRF_K = int(os.getenv("RRF_K", "60"))           # Learn: "A typical value of k is 60"
    SEARCH_DEPTH = int(os.getenv("SEARCH_DEPTH", "20"))

    # Simulated API latency (ms) so the demo "feels" like real calls
    SIM_LATENCY_MS = int(os.getenv("SIM_LATENCY_MS", "120"))

    DEFAULT_LANG = os.getenv("DEMO_LANG", "fr")
    SECRET_KEY = os.getenv("FLASK_SECRET_KEY", "demo-only-not-a-secret")
