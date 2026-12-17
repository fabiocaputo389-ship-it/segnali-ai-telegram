import os
import random
import sqlite3
import time
from datetime import datetime, timezone
from typing import Optional

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

DB_PATH = os.getenv("DB_PATH", "promocripto.db")
CORS_ORIGIN = os.getenv("CORS_ORIGIN", "*")

app = FastAPI(title="PromoCripto.it API", version="1.0.0")

allow_origins = [o.strip() for o in CORS_ORIGIN.split(",") if o.strip()] if CORS_ORIGIN != "*" else ["*"]
app.add_middleware(
    CORSMiddleware,
    allow_origins=allow_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

NET_SYMBOL = {
    "solana": "SOL",
    "ethereum": "ETH",
    "base": "BASE",
    "bnb": "BNB",
    "polygon": "POL",
}
NET_COL = {
    "SOL": "sol",
    "ETH": "eth",
    "BASE": "base_bal",
    "BNB": "bnb",
    "POL": "pol",
}
LEVEL_MAX = {1: 69000.0, 2: 250000.0, 3: 1000000.0, 4: 10000000.0, 5: 50000000.0}

REFERRAL_WELCOME_SOL = 1.5
REFERRAL_INVITER_BONUS_SOL = 0.75
REFERRAL_COMMISSION_RATE = 0.10


def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def gen_contract(network: str) -> str:
    if network == "solana":
        alphabet = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
        return "".join(random.choice(alphabet) for _ in range(44))
    return "0x" + "".join(random.choice("0123456789abcdef") for _ in range(40))


def gen_ref_code(handle: str) -> str:
    base = "".join(ch for ch in handle.upper() if ch.isalnum())[:6] or "PROMO"
    return f"{base}{random.randint(100, 999)}"


def init_db() -> None:
    conn = get_db()
    cur = conn.cursor()
    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            handle TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            referral_code TEXT UNIQUE NOT NULL,
            referred_by TEXT,
            sol REAL DEFAULT 15.0,
            eth REAL DEFAULT 1.2,
            base_bal REAL DEFAULT 0.8,
            bnb REAL DEFAULT 3.5,
            pol REAL DEFAULT 2500.0
        );
        CREATE TABLE IF NOT EXISTS follows (
            follower TEXT NOT NULL,
            target TEXT NOT NULL,
            PRIMARY KEY (follower, target)
        );
        CREATE TABLE IF NOT EXISTS tokens (
            id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            ticker TEXT NOT NULL,
            network TEXT NOT NULL,
            contract_address TEXT NOT NULL,
            creator_handle TEXT NOT NULL,
            description TEXT DEFAULT '',
            virtual_sol REAL DEFAULT 30.0,
            market_cap_eur REAL DEFAULT 25000.0,
            current_level INTEGER DEFAULT 1,
            extra_fee_pct REAL DEFAULT 2.0,
            holder_split_pct REAL DEFAULT 50.0
        );
        CREATE TABLE IF NOT EXISTS orders (
            id TEXT PRIMARY KEY,
            user_handle TEXT NOT NULL,
            token_id TEXT NOT NULL,
            ticker TEXT NOT NULL,
            symbol TEXT NOT NULL,
            side TEXT NOT NULL,
            amount_native REAL NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS posts (
            id TEXT PRIMARY KEY,
            author TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS messages (
            id TEXT PRIMARY KEY,
            from_handle TEXT NOT NULL,
            to_handle TEXT NOT NULL,
            text TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS referral_rewards (
            id TEXT PRIMARY KEY,
            owner_handle TEXT NOT NULL,
            from_handle TEXT NOT NULL,
            type TEXT NOT NULL,
            sol REAL NOT NULL,
            claimed INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS withdrawals (
            id TEXT PRIMARY KEY,
            user_handle TEXT NOT NULL,
            symbol TEXT NOT NULL,
            address TEXT NOT NULL,
            amount REAL NOT NULL,
            fee REAL NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )

    if cur.execute("SELECT COUNT(*) AS c FROM users").fetchone()["c"] == 0:
        cur.executemany(
            "INSERT INTO users (handle, name, referral_code, referred_by, sol) VALUES (?, ?, ?, ?, ?)",
            [
                ("marco_sol", "Marco Rossi", "MARCO100X", None, 15.0),
                ("napoli_100x", "Gennaro Esposito", "PIZZA100X", "marco_sol", 28.4),
                ("milano_bags", "Elena Conti", "MILANOETH", None, 6.2),
            ],
        )
        cur.execute(
            """
            INSERT INTO tokens (
                id, name, ticker, network, contract_address, creator_handle,
                description, virtual_sol, market_cap_eur, current_level, extra_fee_pct, holder_split_pct
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "pizza",
                "Pizza Margherita",
                "PIZZA",
                "solana",
                gen_contract("solana"),
                "napoli_100x",
                "La prima memecoin certificata DOCG su PromoCripto.",
                58.0,
                72000.0,
                1,
                2.0,
                50.0,
            ),
        )
        cur.execute(
            "INSERT INTO posts (id, author, text, created_at) VALUES (?, ?, ?, ?)",
            ("p1", "napoli_100x", "Soglia 69k su $PIZZA pronta per la promozione DEX!", int(time.time() * 1000) - 600000),
        )
        cur.execute(
            "INSERT INTO messages (id, from_handle, to_handle, text, created_at) VALUES (?, ?, ?, ?, ?)",
            ("m1", "napoli_100x", "marco_sol", "Ciao Marco! Hai visto il volume su $PIZZA?", datetime.now(timezone.utc).isoformat()),
        )

    conn.commit()
    conn.close()


init_db()


class RegisterReq(BaseModel):
    handle: str
    name: str = ""
    refCode: str = ""


class ClaimRewardReq(BaseModel):
    rewardId: str


class CreateTokenReq(BaseModel):
    name: str
    ticker: str
    network: str = "solana"
    description: str = ""
    extraFeePct: float = Field(default=2.0, ge=0, le=10)
    holderSplitPct: float = Field(default=50.0, ge=0, le=100)
    devBuy: float = Field(default=0.2, ge=0)


class TradeReq(BaseModel):
    side: str
    amount: float = Field(gt=0)


class WithdrawReq(BaseModel):
    symbol: str = "SOL"
    address: str
    amount: float = Field(gt=0)


class PostReq(BaseModel):
    text: str


class MessageReq(BaseModel):
    to: str
    text: str


class FollowReq(BaseModel):
    target: str


@app.get("/api/health")
def health():
    return {"ok": True, "service": "promocripto-fastapi"}


@app.get("/api/market")
async def get_market():
    fallback = {
        "SOL": {"priceEur": 185.5, "change24h": 2.4},
        "ETH": {"priceEur": 3250.0, "change24h": 1.8},
        "BASE": {"priceEur": 3250.0, "change24h": 1.8},
        "BNB": {"priceEur": 610.0, "change24h": -0.6},
        "POL": {"priceEur": 0.58, "change24h": 3.1},
    }
    url = (
        "https://api.coingecko.com/api/v3/simple/price"
        "?ids=solana,ethereum,binancecoin,polygon-ecosystem-token"
        "&vs_currencies=eur&include_24hr_change=true"
    )
    try:
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(url)
            if resp.status_code != 200:
                return {"market": fallback}
            d = resp.json()
            eth_eur = float(d.get("ethereum", {}).get("eur", fallback["ETH"]["priceEur"]))
            return {
                "market": {
                    "SOL": {
                        "priceEur": float(d.get("solana", {}).get("eur", fallback["SOL"]["priceEur"])),
                        "change24h": round(float(d.get("solana", {}).get("eur_24h_change", 0.0)), 2),
                    },
                    "ETH": {
                        "priceEur": eth_eur,
                        "change24h": round(float(d.get("ethereum", {}).get("eur_24h_change", 0.0)), 2),
                    },
                    "BASE": {
                        "priceEur": eth_eur,
                        "change24h": round(float(d.get("ethereum", {}).get("eur_24h_change", 0.0)), 2),
                    },
                    "BNB": {
                        "priceEur": float(d.get("binancecoin", {}).get("eur", fallback["BNB"]["priceEur"])),
                        "change24h": round(float(d.get("binancecoin", {}).get("eur_24h_change", 0.0)), 2),
                    },
                    "POL": {
                        "priceEur": float(d.get("polygon-ecosystem-token", {}).get("eur", fallback["POL"]["priceEur"])),
                        "change24h": round(float(d.get("polygon-ecosystem-token", {}).get("eur_24h_change", 0.0)), 2),
                    },
                }
            }
    except Exception:
        return {"market": fallback}


@app.get("/api/bootstrap")
def bootstrap():
    conn = get_db()
    users = [dict(r) for r in conn.execute("SELECT * FROM users").fetchall()]
    follows = [dict(r) for r in conn.execute("SELECT * FROM follows").fetchall()]
    rewards = [dict(r) for r in conn.execute("SELECT * FROM referral_rewards").fetchall()]
    withdrawals = [dict(r) for r in conn.execute("SELECT * FROM withdrawals ORDER BY created_at DESC").fetchall()]

    accounts = {}
    for u in users:
        h = u["handle"]
        accounts[h] = {
            "handle": h,
            "name": u["name"],
            "referralCode": u["referral_code"],
            "referredBy": u["referred_by"],
            "balances": {
                "SOL": u["sol"],
                "ETH": u["eth"],
                "BASE": u["base_bal"],
                "BNB": u["bnb"],
                "POL": u["pol"],
            },
            "following": [f["target"] for f in follows if f["follower"] == h],
            "referrals": [x["handle"] for x in users if x["referred_by"] == h],
            "rewards": [
                {
                    "id": r["id"],
                    "owner_handle": r["owner_handle"],
                    "from_handle": r["from_handle"],
                    "type": r["type"],
                    "sol": r["sol"],
                    "claimed": bool(r["claimed"]),
                }
                for r in rewards
                if r["owner_handle"] == h
            ],
            "withdrawals": [w for w in withdrawals if w["user_handle"] == h],
        }

    tokens = [dict(r) for r in conn.execute("SELECT * FROM tokens").fetchall()]
    posts = [dict(r) for r in conn.execute("SELECT * FROM posts ORDER BY created_at DESC").fetchall()]
    messages = [dict(r) for r in conn.execute("SELECT * FROM messages").fetchall()]
    orders = [dict(r) for r in conn.execute("SELECT * FROM orders ORDER BY created_at DESC LIMIT 50").fetchall()]
    conn.close()

    return {
        "accounts": accounts,
        "tokens": tokens,
        "posts": posts,
        "messages": messages,
        "orders": orders,
    }


@app.post("/api/auth/register")
def register(req: RegisterReq, x_user_handle: Optional[str] = Header(default="marco_sol")):
    handle = "".join(ch for ch in req.handle.lower() if ch.isalnum() or ch == "_")
    if not handle:
        raise HTTPException(status_code=400, detail="Handle non valido")

    conn = get_db()
    if conn.execute("SELECT handle FROM users WHERE handle = ?", (handle,)).fetchone():
        conn.close()
        raise HTTPException(status_code=409, detail="Handle già esistente")

    ref_code = req.refCode.strip().upper()
    inviter = conn.execute("SELECT handle FROM users WHERE referral_code = ?", (ref_code,)).fetchone() if ref_code else None
    code = gen_ref_code(handle)
    start_sol = 10.0 + (REFERRAL_WELCOME_SOL if inviter else 0.0)

    conn.execute(
        "INSERT INTO users (handle, name, referral_code, referred_by, sol) VALUES (?, ?, ?, ?, ?)",
        (handle, req.name.strip() or handle, code, inviter["handle"] if inviter else None, start_sol),
    )

    if inviter:
        ts = int(time.time() * 1000)
        conn.execute(
            "INSERT INTO referral_rewards (id, owner_handle, from_handle, type, sol, claimed) VALUES (?, ?, ?, ?, ?, 0)",
            (f"rw_{ts}", inviter["handle"], handle, "Bonus Invito", REFERRAL_INVITER_BONUS_SOL),
        )
        conn.execute(
            "INSERT INTO referral_rewards (id, owner_handle, from_handle, type, sol, claimed) VALUES (?, ?, ?, ?, ?, 1)",
            (f"rw_w_{ts}", handle, inviter["handle"], "Bonus Benvenuto", REFERRAL_WELCOME_SOL),
        )

    conn.commit()
    conn.close()
    return {"handle": handle, "referralCode": code, "referredBy": inviter["handle"] if inviter else None}


@app.post("/api/referrals/claim")
def claim_reward(req: ClaimRewardReq, x_user_handle: str = Header(default="marco_sol")):
    conn = get_db()
    rw = conn.execute(
        "SELECT * FROM referral_rewards WHERE id = ? AND owner_handle = ?",
        (req.rewardId, x_user_handle),
    ).fetchone()
    if not rw or rw["claimed"]:
        conn.close()
        raise HTTPException(status_code=400, detail="Bonus non riscattabile")

    conn.execute("UPDATE referral_rewards SET claimed = 1 WHERE id = ?", (rw["id"],))
    conn.execute("UPDATE users SET sol = ROUND(sol + ?, 5) WHERE handle = ?", (rw["sol"], x_user_handle))
    conn.commit()
    conn.close()
    return {"ok": True, "claimedSol": rw["sol"]}


@app.post("/api/tokens")
def create_token(req: CreateTokenReq, x_user_handle: str = Header(default="marco_sol")):
    name = req.name.strip()
    ticker = req.ticker.strip().upper().replace("$", "")
    network = req.network.lower() if req.network.lower() in NET_SYMBOL else "solana"
    if not name or not ticker:
        raise HTTPException(status_code=400, detail="Nome e ticker obbligatori")

    token_id = f"{ticker.lower()}_{int(time.time() * 1000)}"
    virt_sol = 30.0 + float(req.devBuy) * 0.99
    mcap = virt_sol * 1240.0

    conn = get_db()
    conn.execute(
        """
        INSERT INTO tokens (
            id, name, ticker, network, contract_address, creator_handle,
            description, virtual_sol, market_cap_eur, current_level, extra_fee_pct, holder_split_pct
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
        """,
        (
            token_id,
            name,
            ticker,
            network,
            gen_contract(network),
            x_user_handle,
            req.description.strip(),
            virt_sol,
            mcap,
            float(req.extraFeePct),
            float(req.holderSplitPct),
        ),
    )
    conn.commit()
    conn.close()
    return {"id": token_id, "ticker": ticker, "network": network}


@app.post("/api/tokens/{token_id}/trade")
def trade_token(token_id: str, req: TradeReq, x_user_handle: str = Header(default="marco_sol")):
    side = req.side.lower()
    if side not in ("buy", "sell"):
        raise HTTPException(status_code=400, detail="Side non valido")

    conn = get_db()
    token = conn.execute("SELECT * FROM tokens WHERE id = ?", (token_id,)).fetchone()
    user = conn.execute("SELECT * FROM users WHERE handle = ?", (x_user_handle,)).fetchone()
    if not token or not user:
        conn.close()
        raise HTTPException(status_code=404, detail="Token o utente non trovato")

    sym = NET_SYMBOL.get(token["network"], "SOL")
    col = NET_COL[sym]
    amt = float(req.amount)

    if side == "buy":
        if float(user[col]) < amt:
            conn.close()
            raise HTTPException(status_code=400, detail=f"Saldo {sym} insufficiente")

        platform_fee = amt * 0.01
        extra_fee = amt * (float(token["extra_fee_pct"]) / 100.0)
        creator_cut = extra_fee * (1.0 - float(token["holder_split_pct"]) / 100.0)

        conn.execute(f"UPDATE users SET {col} = ROUND({col} - ?, 5) WHERE handle = ?", (amt, x_user_handle))
        conn.execute(
            f"UPDATE users SET {col} = ROUND({col} + ?, 5) WHERE handle = ?",
            (creator_cut, token["creator_handle"]),
        )

        if user["referred_by"]:
            ref_comm = round(platform_fee * REFERRAL_COMMISSION_RATE, 5)
            if ref_comm > 0:
                conn.execute(
                    f"UPDATE users SET {col} = ROUND({col} + ?, 5) WHERE handle = ?",
                    (ref_comm, user["referred_by"]),
                )
                conn.execute(
                    "INSERT INTO referral_rewards (id, owner_handle, from_handle, type, sol, claimed) VALUES (?, ?, ?, ?, ?, 1)",
                    (f"rw_c_{int(time.time()*1000)}", user["referred_by"], x_user_handle, f"Commissione {sym}", ref_comm),
                )

        new_virt = float(token["virtual_sol"]) + amt * 0.99
        conn.execute(
            "UPDATE tokens SET virtual_sol = ?, market_cap_eur = ? WHERE id = ?",
            (new_virt, new_virt * 1240.0, token_id),
        )
    else:
        native_out = amt * 0.0000002
        conn.execute(f"UPDATE users SET {col} = ROUND({col} + ?, 5) WHERE handle = ?", (native_out, x_user_handle))
        new_virt = max(30.0, float(token["virtual_sol"]) - native_out)
        conn.execute(
            "UPDATE tokens SET virtual_sol = ?, market_cap_eur = ? WHERE id = ?",
            (new_virt, new_virt * 1240.0, token_id),
        )

    conn.execute(
        "INSERT INTO orders (id, user_handle, token_id, ticker, symbol, side, amount_native, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (
            f"ord_{int(time.time() * 1000)}",
            x_user_handle,
            token_id,
            token["ticker"],
            sym,
            side,
            amt,
            datetime.now(timezone.utc).isoformat(),
        ),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/tokens/{token_id}/promote")
def promote_token(token_id: str):
    conn = get_db()
    token = conn.execute("SELECT * FROM tokens WHERE id = ?", (token_id,)).fetchone()
    if not token:
        conn.close()
        raise HTTPException(status_code=404, detail="Token non trovato")

    cur_lvl = int(token["current_level"])
    if cur_lvl >= 5:
        conn.close()
        raise HTTPException(status_code=400, detail="Già al livello massimo Colossi")

    max_req = LEVEL_MAX[cur_lvl]
    if float(token["market_cap_eur"]) < max_req:
        conn.close()
        raise HTTPException(
            status_code=400,
            detail=f"Promozione bloccata: raggiungi €{max_req:,.0f} di Market Cap",
        )

    next_lvl = cur_lvl + 1
    conn.execute("UPDATE tokens SET current_level = ? WHERE id = ?", (next_lvl, token_id))
    conn.commit()
    conn.close()
    return {"ok": True, "current_level": next_lvl}


@app.post("/api/withdrawals")
def withdraw(req: WithdrawReq, x_user_handle: str = Header(default="marco_sol")):
    sym = req.symbol.upper() if req.symbol.upper() in NET_COL else "SOL"
    col = NET_COL[sym]
    fee = 0.5 if sym == "SOL" else 0.003
    total_needed = float(req.amount) + fee

    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE handle = ?", (x_user_handle,)).fetchone()
    if not user or float(user[col]) < total_needed:
        conn.close()
        raise HTTPException(status_code=400, detail=f"Saldo {sym} insufficiente (inclusa fee {fee})")

    conn.execute(f"UPDATE users SET {col} = ROUND({col} - ?, 5) WHERE handle = ?", (total_needed, x_user_handle))
    w_id = f"w_{int(time.time() * 1000)}"
    conn.execute(
        "INSERT INTO withdrawals (id, user_handle, symbol, address, amount, fee, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'Completato', ?)",
        (w_id, x_user_handle, sym, req.address.strip(), float(req.amount), fee, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "id": w_id}


@app.post("/api/posts")
def create_post(req: PostReq, x_user_handle: str = Header(default="marco_sol")):
    text = req.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Testo vuoto")
    conn = get_db()
    conn.execute(
        "INSERT INTO posts (id, author, text, created_at) VALUES (?, ?, ?, ?)",
        (f"p_{int(time.time() * 1000)}", x_user_handle, text, int(time.time() * 1000)),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/messages")
def send_message(req: MessageReq, x_user_handle: str = Header(default="marco_sol")):
    text = req.text.strip()
    if not req.to or not text:
        raise HTTPException(status_code=400, detail="Destinatario o testo mancante")
    conn = get_db()
    conn.execute(
        "INSERT INTO messages (id, from_handle, to_handle, text, created_at) VALUES (?, ?, ?, ?, ?)",
        (f"m_{int(time.time() * 1000)}", x_user_handle, req.to, text, datetime.now(timezone.utc).isoformat()),
    )
    conn.commit()
    conn.close()
    return {"ok": True}


@app.post("/api/follow")
def toggle_follow(req: FollowReq, x_user_handle: str = Header(default="marco_sol")):
    target = req.target.strip()
    if not target or target == x_user_handle:
        raise HTTPException(status_code=400, detail="Target non valido")
    conn = get_db()
    exists = conn.execute("SELECT 1 FROM follows WHERE follower = ? AND target = ?", (x_user_handle, target)).fetchone()
    if exists:
        conn.execute("DELETE FROM follows WHERE follower = ? AND target = ?", (x_user_handle, target))
        following = False
    else:
        conn.execute("INSERT INTO follows (follower, target) VALUES (?, ?)", (x_user_handle, target))
        following = True
    conn.commit()
    conn.close()
    return {"ok": True, "following": following}
