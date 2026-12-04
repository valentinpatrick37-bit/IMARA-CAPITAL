from pydantic import BaseModel, Field, ConfigDict
from typing import Literal, Optional
from datetime import datetime

class AccountRegister(BaseModel):
    account_name: str = Field(min_length=1, max_length=100)
    broker: str = Field(min_length=1, max_length=120)
    kind: Literal["prop", "live", "demo"] = "prop"
    currency: str = "USD"
    mt5_login: int
    mt5_server: str
    terminal_label: str = "MT5"

class TradeSnapshot(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    fingerprint: str = Field(min_length=1, max_length=180)
    position_id: int
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["LONG", "SHORT"]
    volume: float = Field(gt=0, le=1000)
    open_time: datetime
    close_time: Optional[datetime] = None
    entry_price: float
    exit_price: Optional[float] = None
    initial_sl: Optional[float] = None
    sl: Optional[float] = None
    tp: Optional[float] = None
    commission: float = 0
    swap: float = 0
    profit: float = 0
    risk_amount: Optional[float] = None
    r_multiple: Optional[float] = None
    strategy: Optional[str] = None

class SyncBatch(BaseModel):
    mt5_login: int
    mt5_server: str
    balance: float = Field(ge=0)
    equity: float = Field(ge=0)
    currency: str
    margin: float | None = None
    free_margin: float | None = None
    trades: list[TradeSnapshot] = Field(default_factory=list, max_length=500)

class BackfillTrade(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    fingerprint: str = Field(min_length=1, max_length=180)
    symbol: str = Field(min_length=1, max_length=32)
    side: Literal["LONG", "SHORT"]
    strategy: Optional[str] = None
    open_time: datetime
    close_time: datetime
    entry_price: float
    exit_price: Optional[float] = None
    initial_sl: Optional[float] = None
    risk_amount: Optional[float] = None
    r_multiple: float
    score: Optional[float] = None
    notes: Optional[str] = None

class BackfillBatch(BaseModel):
    mt5_login: int
    mt5_server: str = Field(min_length=1, max_length=120)
    symbol: str = Field(min_length=1, max_length=32)
    period_days: int = Field(default=60, ge=1, le=60)
    trades: list[BackfillTrade] = Field(default_factory=list, max_length=5000)

class MacroObservation(BaseModel):
    asset: Literal["usd", "eur", "gold", "gbp", "jpy"]
    pillar: str
    value: int = Field(ge=-2, le=2)
    source: str
    observed_at: datetime
    note: str = ""

class ExecutionAck(BaseModel):
    status: Literal["executed", "rejected", "failed"]
    result: dict = Field(default_factory=dict)
