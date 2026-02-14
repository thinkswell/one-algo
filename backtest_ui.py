"""
Backtest Dashboard – Visual backtesting UI powered by Streamlit.

Launch:
    streamlit run backtest_ui.py
"""

import sys
from pathlib import Path

# Ensure project root is importable
sys.path.insert(0, str(Path(__file__).resolve().parent))

import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
from datetime import datetime, timedelta

from config import DEFAULT_INITIAL_CAPITAL, DEFAULT_COMMISSION_PCT, DEFAULT_SLIPPAGE_PCT
from data.fetcher import HistoricalDataFetcher, FetcherError
from backtest.engine import BacktestEngine
from backtest.metrics import calculate_metrics

# ── Strategy imports ──────────────────────────────────────────────────────────
from strategies.examples.rubber_band import RubberBandV1, RubberBandV2
from strategies.examples.zscore_vwap import ZScoreVwapV1, ZScoreVwapV2
from strategies.examples.cumulative_rsi import CumulativeRsiV1, CumulativeRsiV2
from strategies.examples.manas_arora import ManasAroraV1, ManasAroraV2

# ── Strategy registry ─────────────────────────────────────────────────────────
# Format: "Display Name": {"cls": StrategyClass, "interval": "...", "intraday": bool}
STRATEGIES = {
    "Rubber Band V1 (BB+RSI2 Daily)": {"cls": RubberBandV1, "interval": "D", "intraday": False},
    "Rubber Band V2 (BB+RSI2+Vol Daily)": {"cls": RubberBandV2, "interval": "D", "intraday": False},
    "Z-Score VWAP V1 (5m Intraday)": {"cls": ZScoreVwapV1, "interval": "5m", "intraday": True},
    "Z-Score VWAP V2 (5m Strict)": {"cls": ZScoreVwapV2, "interval": "5m", "intraday": True},
    "Cumulative RSI V1 (Daily Swing)": {"cls": CumulativeRsiV1, "interval": "D", "intraday": False},
    "Cumulative RSI V2 (Daily Strict)": {"cls": CumulativeRsiV2, "interval": "D", "intraday": False},
    "Manas Arora V1 (SVRO 5m Intraday)": {"cls": ManasAroraV1, "interval": "5m", "intraday": True},
    "Manas Arora V2 (Tight Action Daily)": {"cls": ManasAroraV2, "interval": "D", "intraday": False},
}

POPULAR_STOCKS = [
    "SBIN", "RELIANCE", "INFY", "HDFCBANK", "ITC",
    "TCS", "ICICIBANK", "KOTAKBANK", "HINDUNILVR", "BHARTIARTL",
    "AXISBANK", "WIPRO", "MARUTI", "TATAMOTORS", "SUNPHARMA",
    "LT", "BAJFINANCE", "ADANIENT", "NTPC", "POWERGRID",
]

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="Algo Backtest Dashboard",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ────────────────────────────────────────────────────────────────
st.markdown("""
<style>
    /* Overall dark-friendly styling */
    .metric-card {
        background: linear-gradient(135deg, #1a1a2e 0%, #16213e 100%);
        border: 1px solid #0f3460;
        border-radius: 12px;
        padding: 16px;
        text-align: center;
    }
    .metric-value {
        font-size: 1.8rem;
        font-weight: 700;
        margin: 4px 0;
    }
    .metric-label {
        font-size: 0.85rem;
        opacity: 0.7;
        text-transform: uppercase;
        letter-spacing: 0.5px;
    }
    .positive { color: #00e676; }
    .negative { color: #ff5252; }
    .neutral  { color: #90caf9; }
    div[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #0d1117 0%, #161b22 100%);
    }
    .trade-row-win { background-color: rgba(0, 230, 118, 0.08); }
    .trade-row-loss { background-color: rgba(255, 82, 82, 0.08); }
</style>
""", unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════════════════
# SIDEBAR – Input parameters
# ═══════════════════════════════════════════════════════════════════════════════
with st.sidebar:
    st.markdown("## 📊 Backtest Configuration")
    st.markdown("---")

    if not STRATEGIES:
        st.warning("No strategies registered yet. Add strategies to the STRATEGIES dict in backtest_ui.py.")
        st.stop()

    # ── Strategy Selection ────────────────────────────────────────────────
    st.markdown("### Strategy")
    strategy_name = st.selectbox(
        "Select Strategy",
        options=list(STRATEGIES.keys()),
        index=0,
        help="Choose a strategy to backtest.",
    )
    strat_info = STRATEGIES[strategy_name]

    # Show strategy info
    strat_instance = strat_info["cls"]()
    st.info(
        f"**{strat_instance.name}** v{strat_instance.version}\n\n"
        f"Type: {'Intraday (MIS)' if strat_info['intraday'] else 'Positional (CNC)'}\n\n"
        f"Interval: {strat_info['interval']}\n\n"
        f"Params: {strat_instance.get_params()}"
    )

    st.markdown("---")

    # ── Stock Selection ───────────────────────────────────────────────────
    st.markdown("### Stock")
    col_sym, col_exch = st.columns([3, 1])
    with col_sym:
        symbol = st.selectbox(
            "Symbol",
            options=POPULAR_STOCKS,
            index=0,
            help="NSE stock symbol",
        )
        custom_symbol = st.text_input(
            "Or enter custom symbol",
            placeholder="e.g. BAJFINANCE",
        )
        if custom_symbol.strip():
            symbol = custom_symbol.strip().upper()
    with col_exch:
        exchange = st.selectbox("Exchange", ["NSE", "BSE", "NFO", "MCX"], index=0)

    st.markdown("---")

    # ── Date Range ────────────────────────────────────────────────────────
    st.markdown("### Date Range")
    today = datetime.now().date()
    col_from, col_to = st.columns(2)
    with col_from:
        start_date = st.date_input(
            "From",
            value=today - timedelta(days=365),
            max_value=today,
        )
    with col_to:
        end_date = st.date_input(
            "To",
            value=today,
            max_value=today,
        )

    st.markdown("---")

    # ── Capital & Costs ───────────────────────────────────────────────────
    st.markdown("### Capital & Costs")
    capital = st.number_input(
        "Initial Capital (₹)",
        min_value=10_000.0,
        max_value=10_000_000.0,
        value=100_000.0,
        step=10_000.0,
        format="%.0f",
    )
    col_c, col_s = st.columns(2)
    with col_c:
        commission = st.number_input(
            "Commission %",
            min_value=0.0,
            max_value=1.0,
            value=DEFAULT_COMMISSION_PCT,
            step=0.01,
            format="%.3f",
        )
    with col_s:
        slippage = st.number_input(
            "Slippage %",
            min_value=0.0,
            max_value=1.0,
            value=DEFAULT_SLIPPAGE_PCT,
            step=0.01,
            format="%.3f",
        )

    st.markdown("---")

    # ── Compare mode ──────────────────────────────────────────────────────
    st.markdown("### Compare (Optional)")
    compare_enabled = st.checkbox("Compare with another strategy", value=False)
    compare_strategy_name = None
    if compare_enabled:
        compare_strategy_name = st.selectbox(
            "Compare Against",
            options=[k for k in STRATEGIES.keys() if k != strategy_name],
            index=0,
        )

    st.markdown("---")

    # ── Run Button ────────────────────────────────────────────────────────
    run_clicked = st.button(
        "🚀 Run Backtest",
        use_container_width=True,
        type="primary",
    )


# ═══════════════════════════════════════════════════════════════════════════════
# HELPER FUNCTIONS
# ═══════════════════════════════════════════════════════════════════════════════

def run_single_backtest(strat_info, symbol, exchange, start_str, end_str, capital, commission, slippage):
    """Fetch data & run backtest, return (result, metrics, data) or raise."""
    strat = strat_info["cls"]()
    interval = strat_info["interval"]
    intraday = strat_info["intraday"]

    fetcher = HistoricalDataFetcher()
    data = fetcher.fetch(
        symbol=symbol,
        exchange=exchange,
        interval=interval,
        start_date=start_str,
        end_date=end_str,
        use_cache=True,
    )
    if data.empty:
        raise ValueError("No data returned. Check symbol/exchange/dates.")

    engine = BacktestEngine(
        initial_capital=capital,
        commission_pct=commission,
        slippage_pct=slippage,
        intraday=intraday,
    )
    result = engine.run(strat, data, symbol, exchange, interval)
    metrics = calculate_metrics(result)
    return result, metrics, data


def make_equity_chart(result, title="Equity Curve"):
    """Build a Plotly equity curve + drawdown chart."""
    eq = result.equity_curve
    if not eq:
        return None

    df = pd.DataFrame(eq)
    df["timestamp"] = pd.to_datetime(df["timestamp"])

    fig = make_subplots(
        rows=2, cols=1,
        shared_xaxes=True,
        vertical_spacing=0.08,
        row_heights=[0.7, 0.3],
        subplot_titles=[title, "Drawdown"],
    )

    # Equity line
    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["equity"],
            mode="lines",
            name="Equity",
            line=dict(color="#00e676", width=2),
            fill="tozeroy",
            fillcolor="rgba(0, 230, 118, 0.08)",
        ),
        row=1, col=1,
    )

    # Drawdown area
    fig.add_trace(
        go.Scatter(
            x=df["timestamp"],
            y=df["drawdown"],
            mode="lines",
            name="Drawdown",
            line=dict(color="#ff5252", width=1.5),
            fill="tozeroy",
            fillcolor="rgba(255, 82, 82, 0.12)",
        ),
        row=2, col=1,
    )

    fig.update_layout(
        height=500,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=40, r=20, t=40, b=20),
        showlegend=False,
        xaxis_rangeslider_visible=False,
    )
    fig.update_yaxes(title_text="₹", row=1, col=1)
    fig.update_yaxes(title_text="₹", row=2, col=1)

    return fig


def make_candlestick_chart(data, trades, symbol):
    """Build a candlestick chart with trade markers."""
    df = data.copy()
    if "timestamp" in df.columns:
        df["timestamp"] = pd.to_datetime(df["timestamp"])
    elif "date" in df.columns:
        df["timestamp"] = pd.to_datetime(df["date"])
    else:
        df["timestamp"] = df.index

    fig = go.Figure()

    # Candlesticks
    fig.add_trace(
        go.Candlestick(
            x=df["timestamp"],
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name=symbol,
            increasing_line_color="#00e676",
            decreasing_line_color="#ff5252",
        )
    )

    # Trade markers
    buy_times, buy_prices = [], []
    sell_times, sell_prices = [], []
    for t in trades:
        if t.action == "BUY":
            buy_times.append(t.entry_time)
            buy_prices.append(t.entry_price)
            if t.exit_time:
                sell_times.append(t.exit_time)
                sell_prices.append(t.exit_price)
        else:
            sell_times.append(t.entry_time)
            sell_prices.append(t.entry_price)
            if t.exit_time:
                buy_times.append(t.exit_time)
                buy_prices.append(t.exit_price)

    if buy_times:
        fig.add_trace(go.Scatter(
            x=buy_times, y=buy_prices,
            mode="markers",
            name="Buy",
            marker=dict(symbol="triangle-up", size=12, color="#00e676", line=dict(width=1, color="white")),
        ))
    if sell_times:
        fig.add_trace(go.Scatter(
            x=sell_times, y=sell_prices,
            mode="markers",
            name="Sell",
            marker=dict(symbol="triangle-down", size=12, color="#ff5252", line=dict(width=1, color="white")),
        ))

    fig.update_layout(
        height=450,
        template="plotly_dark",
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        margin=dict(l=40, r=20, t=30, b=20),
        xaxis_rangeslider_visible=False,
        title=f"{symbol} Price Chart with Trade Signals",
    )
    return fig


def metric_card(label, value, prefix="", suffix="", delta_color=None):
    """Render a metric with color."""
    color_class = "neutral"
    if delta_color == "positive":
        color_class = "positive"
    elif delta_color == "negative":
        color_class = "negative"

    st.markdown(f"""
    <div class="metric-card">
        <div class="metric-label">{label}</div>
        <div class="metric-value {color_class}">{prefix}{value}{suffix}</div>
    </div>
    """, unsafe_allow_html=True)


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN CONTENT
# ═══════════════════════════════════════════════════════════════════════════════

st.markdown("# 📊 Algo Backtest Dashboard")

if not STRATEGIES:
    st.info("No strategies registered yet. Build a strategy, then add it to the `STRATEGIES` dict in `backtest_ui.py`.")
    st.markdown("""
    ### Your Risk Management Rules (built into `strategies/risk_manager.py`)

    | Rule | Value |
    |---|---|
    | Portfolio risk per trade | 0.25% |
    | Max stop loss | 5% of entry price |
    | ATR trailing stop | 1.5-2.5x ATR (adapts to volatility) |
    | Breakeven stop | Move SL to entry after +1x ATR profit |
    | Time-based exit | Close if not profitable after N bars |
    | Same-day adverse exit | Exit if losing on entry day |
    | Pyramiding | Up to 10 positions, 0.25% risk each |

    ### How to add a new strategy

    1. Create a file in `strategies/examples/` (e.g. `my_strategy.py`)
    2. Subclass `Strategy` from `strategies.base`
    3. Use `RiskManager` from `strategies.risk_manager` for exits
    4. Register in `backtest/cli.py` and `backtest_ui.py`
    """)
    st.stop()

st.markdown(f"**{strategy_name}** on **{exchange}:{symbol}** | {start_date} → {end_date}")
st.markdown("---")

if not run_clicked:
    st.markdown("Select a strategy and click **Run Backtest** to see results.")
    st.stop()


# ── Run Backtest ──────────────────────────────────────────────────────────────
start_str = start_date.strftime("%Y-%m-%d")
end_str = end_date.strftime("%Y-%m-%d")

try:
    with st.spinner(f"Running {strategy_name} on {symbol}..."):
        result, metrics, data = run_single_backtest(
            strat_info, symbol, exchange, start_str, end_str,
            capital, commission, slippage,
        )
except FetcherError as e:
    st.error(f"Data fetch error: {e}")
    st.stop()
except Exception as e:
    st.error(f"Backtest error: {e}")
    st.stop()


# ── KEY METRICS ROW ──────────────────────────────────────────────────────────
st.markdown("## Key Metrics")
c1, c2, c3, c4, c5, c6 = st.columns(6)

with c1:
    pnl = metrics["total_pnl"]
    metric_card(
        "Total P&L",
        f"₹{pnl:,.2f}",
        delta_color="positive" if pnl > 0 else "negative" if pnl < 0 else "neutral",
    )
with c2:
    metric_card(
        "Win Rate",
        f"{metrics['win_rate']:.1f}%",
        delta_color="positive" if metrics["win_rate"] > 50 else "negative",
    )
with c3:
    metric_card(
        "Sharpe Ratio",
        f"{metrics['sharpe_ratio']:.2f}",
        delta_color="positive" if metrics["sharpe_ratio"] > 0.5 else "negative" if metrics["sharpe_ratio"] < 0 else "neutral",
    )
with c4:
    metric_card("Total Trades", str(metrics["total_trades"]))
with c5:
    metric_card(
        "Max Drawdown",
        f"₹{metrics['max_drawdown']:,.2f}",
        delta_color="negative" if metrics["max_drawdown"] > 0 else "neutral",
    )
with c6:
    metric_card(
        "Profit Factor",
        f"{metrics['profit_factor']:.2f}",
        delta_color="positive" if metrics["profit_factor"] > 1.5 else "negative" if metrics["profit_factor"] < 1 else "neutral",
    )

st.markdown("")

# ── EQUITY CURVE ──────────────────────────────────────────────────────────────
st.markdown("## Equity Curve & Drawdown")
eq_chart = make_equity_chart(result, title=f"Equity — {strategy_name}")
if eq_chart:
    st.plotly_chart(eq_chart, use_container_width=True)
else:
    st.warning("No equity curve data (no trades generated).")

# ── PRICE CHART WITH TRADE MARKERS ───────────────────────────────────────────
st.markdown("## Price Chart with Trade Signals")
candle_chart = make_candlestick_chart(data, result.trades, symbol)
st.plotly_chart(candle_chart, use_container_width=True)


# ── DETAILED METRICS TABLE ────────────────────────────────────────────────────
st.markdown("## Detailed Metrics")
col_left, col_right = st.columns(2)

with col_left:
    st.markdown("#### Returns")
    returns_data = {
        "Metric": ["Total P&L", "Total P&L %", "Net P&L", "Initial Capital", "Final Capital"],
        "Value": [
            f"₹{metrics['total_pnl']:,.2f}",
            f"{metrics['total_pnl_pct']:.2f}%",
            f"₹{metrics['net_pnl']:,.2f}",
            f"₹{metrics['initial_capital']:,.2f}",
            f"₹{metrics['final_capital']:,.2f}",
        ],
    }
    st.dataframe(pd.DataFrame(returns_data), hide_index=True, use_container_width=True)

    st.markdown("#### Risk")
    risk_data = {
        "Metric": ["Max Drawdown", "Max Drawdown %", "Sharpe Ratio", "Calmar Ratio"],
        "Value": [
            f"₹{metrics['max_drawdown']:,.2f}",
            f"{metrics['max_drawdown_pct']:.2f}%",
            f"{metrics['sharpe_ratio']:.4f}",
            f"{metrics['calmar_ratio']:.4f}",
        ],
    }
    st.dataframe(pd.DataFrame(risk_data), hide_index=True, use_container_width=True)

with col_right:
    st.markdown("#### Trades")
    trade_data = {
        "Metric": [
            "Total Trades", "Winning", "Losing", "Win Rate",
            "Avg Win", "Avg Loss", "Win/Loss Ratio",
        ],
        "Value": [
            str(metrics["total_trades"]),
            str(metrics["winning_trades"]),
            str(metrics["losing_trades"]),
            f"{metrics['win_rate']:.1f}%",
            f"₹{metrics['avg_win']:,.2f}",
            f"₹{metrics['avg_loss']:,.2f}",
            f"{metrics['avg_win_loss_ratio']:.2f}",
        ],
    }
    st.dataframe(pd.DataFrame(trade_data), hide_index=True, use_container_width=True)

    st.markdown("#### Performance")
    perf_data = {
        "Metric": [
            "Profit Factor", "Expectancy", "Largest Win",
            "Largest Loss", "Avg Bars Held", "Total Commission",
        ],
        "Value": [
            f"{metrics['profit_factor']:.2f}",
            f"₹{metrics['expectancy']:,.2f}",
            f"₹{metrics['largest_win']:,.2f}",
            f"₹{metrics['largest_loss']:,.2f}",
            f"{metrics['avg_bars_held']:.1f}",
            f"₹{metrics['total_commission']:,.2f}",
        ],
    }
    st.dataframe(pd.DataFrame(perf_data), hide_index=True, use_container_width=True)


# ── TRADE LOG ─────────────────────────────────────────────────────────────────
st.markdown("## Trade Log")
if result.trades:
    trade_rows = []
    for i, t in enumerate(result.trades, 1):
        pnl_val = t.pnl if t.pnl is not None else 0
        trade_rows.append({
            "#": i,
            "Action": t.action,
            "Entry Time": str(t.entry_time)[:19],
            "Entry Price": f"₹{t.entry_price:,.2f}",
            "Exit Time": str(t.exit_time)[:19] if t.exit_time else "Open",
            "Exit Price": f"₹{t.exit_price:,.2f}" if t.exit_price else "—",
            "P&L": f"₹{pnl_val:,.2f}",
            "P&L %": f"{t.pnl_pct:.2f}%" if t.pnl_pct else "—",
            "Bars": t.bars_held,
            "Exit Reason": t.reason_exit[:40],
        })
    trade_df = pd.DataFrame(trade_rows)
    st.dataframe(trade_df, hide_index=True, use_container_width=True, height=400)
else:
    st.info("No trades were generated for this period. Try a different date range or stock.")


# ═══════════════════════════════════════════════════════════════════════════════
# COMPARISON MODE
# ═══════════════════════════════════════════════════════════════════════════════

if compare_enabled and compare_strategy_name:
    st.markdown("---")
    st.markdown(f"## Strategy Comparison: {strategy_name} vs {compare_strategy_name}")

    compare_info = STRATEGIES[compare_strategy_name]
    try:
        with st.spinner(f"Running {compare_strategy_name} on {symbol}..."):
            result_b, metrics_b, _ = run_single_backtest(
                compare_info, symbol, exchange, start_str, end_str,
                capital, commission, slippage,
            )
    except Exception as e:
        st.error(f"Comparison backtest error: {e}")
        st.stop()

    # Side-by-side metrics
    comp_metrics = [
        ("Total P&L", "total_pnl", "₹", True),
        ("Win Rate %", "win_rate", "%", True),
        ("Sharpe Ratio", "sharpe_ratio", "", True),
        ("Profit Factor", "profit_factor", "", True),
        ("Total Trades", "total_trades", "", False),
        ("Max Drawdown", "max_drawdown", "₹", False),
        ("Avg Win", "avg_win", "₹", True),
        ("Avg Loss", "avg_loss", "₹", False),
        ("Expectancy", "expectancy", "₹", True),
        ("Calmar Ratio", "calmar_ratio", "", True),
    ]

    comp_rows = []
    for label, key, unit, higher_better in comp_metrics:
        val_a = metrics[key]
        val_b = metrics_b[key]
        if unit == "₹":
            str_a = f"₹{val_a:,.2f}"
            str_b = f"₹{val_b:,.2f}"
        elif unit == "%":
            str_a = f"{val_a:.1f}%"
            str_b = f"{val_b:.1f}%"
        else:
            str_a = f"{val_a:.2f}"
            str_b = f"{val_b:.2f}"

        if higher_better:
            winner = "A" if val_a > val_b else "B" if val_b > val_a else "Tie"
        else:
            winner = "A" if val_a < val_b else "B" if val_b < val_a else "Tie"

        comp_rows.append({
            "Metric": label,
            strategy_name: str_a,
            compare_strategy_name: str_b,
            "Winner": f"← {strategy_name}" if winner == "A" else f"{compare_strategy_name} →" if winner == "B" else "Tie",
        })

    comp_df = pd.DataFrame(comp_rows)
    st.dataframe(comp_df, hide_index=True, use_container_width=True)

    # Overlay equity curves
    st.markdown("### Equity Curves Overlay")
    if result.equity_curve and result_b.equity_curve:
        eq_a = pd.DataFrame(result.equity_curve)
        eq_b = pd.DataFrame(result_b.equity_curve)
        eq_a["timestamp"] = pd.to_datetime(eq_a["timestamp"])
        eq_b["timestamp"] = pd.to_datetime(eq_b["timestamp"])

        fig_comp = go.Figure()
        fig_comp.add_trace(go.Scatter(
            x=eq_a["timestamp"], y=eq_a["equity"],
            mode="lines", name=strategy_name,
            line=dict(color="#00e676", width=2),
        ))
        fig_comp.add_trace(go.Scatter(
            x=eq_b["timestamp"], y=eq_b["equity"],
            mode="lines", name=compare_strategy_name,
            line=dict(color="#42a5f5", width=2),
        ))
        fig_comp.update_layout(
            height=400,
            template="plotly_dark",
            paper_bgcolor="rgba(0,0,0,0)",
            plot_bgcolor="rgba(0,0,0,0)",
            margin=dict(l=40, r=20, t=20, b=20),
            yaxis_title="₹",
        )
        st.plotly_chart(fig_comp, use_container_width=True)


# ── FOOTER ────────────────────────────────────────────────────────────────────
st.markdown("---")
st.markdown(
    "<div style='text-align: center; opacity: 0.5; font-size: 0.8rem;'>"
    "Algo Backtest Dashboard | Data powered by OpenAlgo API"
    "</div>",
    unsafe_allow_html=True,
)
