"""Hidden Markov regime switch: a three-state model of daily returns (calm, trending, panic), fitted by Baum-Welch.

Source: the idea in a post by @sopersone on X (Nov 27, 2026, https://x.com/sopersone/status/2126311283893121525):
markets move between hidden states such as calm, trending and panic that you can't see directly, and a Hidden Markov
Model infers which one you are in from the price action you can see. The post points to the free Hidden Markov Model
chapter of Jurafsky and Martin's "Speech and Language Processing" (Stanford), which walks through the forward
algorithm and the Baum-Welch algorithm, co-invented by Leonard Baum, one of Jim Simons' first trading partners.

The post gives the model, not a trading rule. Ours, for each coin:
  * Model: three hidden states, each with its own mean and spread of daily log returns (Gaussian), and a 3x3 table of
    the odds of moving from one state to another.
  * Fit: Baum-Welch (60 rounds at most) on the last 365 daily returns, refitted once a week, on the Sunday candle. Every
    fit starts from the same place (state means at the 10th, 50th and 90th percentile of the window, the window's
    spread, 90% odds of staying in a state), so a fit depends only on the 365 days it reads.
  * Each day: the forward algorithm gives the odds of each state today from the returns up to today and no later.
  * The state with the widest spread is "panic". Hold the coin while tomorrow's expected return under the model is
    above zero and the odds of being in panic tomorrow are under one half; sell when either fails.

What is different from the post, and why:
  * No trading bot or AI in the loop: the model is written out in numpy, so the file needs nothing but Freqtrade.
  * Five coins, one slot each: the five largest of the lab's 20 coins (BTC, ETH, SOL, BNB, XRP). Spot, long only.
Our own code, written from the post's description and the chapter. Not affiliated with or endorsed by the author.

Signals use closed daily candles and fill at the next day's open.

FROZEN: once this file is deployed it is never edited. A corrected or added rule is a new class in a new file.
"""
import numpy as np
from pandas import DataFrame

from freqtrade.strategy import IStrategy

TOP5 = ("BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT")
K = 3            # hidden states
WINDOW = 365     # daily returns per fit
ROUNDS = 60      # Baum-Welch rounds at most
STAY = 0.9       # starting odds of staying in a state
VAR_FLOOR = 1e-6


def _emit(x: np.ndarray, mu: np.ndarray, var: np.ndarray) -> np.ndarray:
    """Gaussian likelihood of each return under each state, shape (n, K)."""
    d = x[:, None] - mu[None, :]
    return np.exp(-0.5 * d * d / var[None, :]) / np.sqrt(2.0 * np.pi * var[None, :]) + 1e-300


def _forward(b: np.ndarray, a: np.ndarray, start: np.ndarray):
    """Scaled forward pass: alpha[t] = odds of each state at t given the returns up to t. Returns (alpha, scales)."""
    n = len(b)
    alpha = np.empty((n, K))
    c = np.empty(n)
    p = start * b[0]
    c[0] = p.sum()
    alpha[0] = p / c[0]
    for t in range(1, n):
        p = (alpha[t - 1] @ a) * b[t]
        c[t] = p.sum()
        alpha[t] = p / c[t]
    return alpha, c


def _fit(x: np.ndarray):
    """Baum-Welch on one window. Returns (start odds, transition table, means, variances)."""
    mu = np.quantile(x, [0.1, 0.5, 0.9])
    var = np.full(K, max(float(x.var()), VAR_FLOOR))
    a = np.full((K, K), (1.0 - STAY) / (K - 1))
    np.fill_diagonal(a, STAY)
    pi = np.full(K, 1.0 / K)
    n = len(x)
    last = -np.inf
    for _ in range(ROUNDS):
        b = _emit(x, mu, var)
        alpha, c = _forward(b, a, pi)
        beta = np.empty((n, K))
        beta[-1] = 1.0
        for t in range(n - 2, -1, -1):
            beta[t] = (a @ (b[t + 1] * beta[t + 1])) / c[t + 1]
        gamma = alpha * beta
        gamma /= gamma.sum(axis=1, keepdims=True)
        xi = np.zeros((K, K))
        for t in range(n - 1):
            m = alpha[t][:, None] * a * (b[t + 1] * beta[t + 1])[None, :] / c[t + 1]
            xi += m
        pi = gamma[0]
        a = xi / xi.sum(axis=1, keepdims=True)
        w = gamma.sum(axis=0)
        mu = (gamma * x[:, None]).sum(axis=0) / w
        var = np.maximum((gamma * (x[:, None] - mu[None, :]) ** 2).sum(axis=0) / w, VAR_FLOOR)
        ll = float(np.log(c).sum())
        if ll - last < 1e-6:
            break
        last = ll
    return pi, a, mu, var


def _regime_signal(close: np.ndarray, refit: np.ndarray):
    """For each day: tomorrow's expected log return and tomorrow's odds of panic, from the latest weekly fit and the
    returns up to that day. NaN until the first fit has a full window."""
    n = len(close)
    r = np.full(n, np.nan)
    r[1:] = np.log(close[1:] / close[:-1])
    exp_ret = np.full(n, np.nan)
    p_panic = np.full(n, np.nan)
    fit_days = [i for i in range(n) if refit[i] and i - WINDOW + 1 >= 1 and np.isfinite(r[i - WINDOW + 1:i + 1]).all()]
    for j, i in enumerate(fit_days):
        lo = i - WINDOW + 1
        pi, a, mu, var = _fit(r[lo:i + 1])
        panic = int(np.argmax(var))
        end = fit_days[j + 1] if j + 1 < len(fit_days) else n
        seg = r[lo:end]
        if not np.isfinite(seg).all():  # a gap in the candles: stop this fit's days there
            ok = np.isfinite(seg)
            seg = seg[:int(np.argmin(ok)) if not ok.all() else len(seg)]
        alpha, _ = _forward(_emit(seg, mu, var), a, pi)
        nxt = alpha @ a  # odds of each state tomorrow
        for t in range(i, lo + len(seg)):
            k = t - lo
            exp_ret[t] = float(nxt[k] @ mu)
            p_panic[t] = float(nxt[k][panic])
    return exp_ret, p_panic


class TASHmmRegime1d(IStrategy):
    """A three-state Hidden Markov Model of daily returns (calm, trending, panic), refitted weekly by Baum-Welch on the
    last 365 days. Hold a coin while tomorrow's expected return is above zero and the odds of panic are under half.
    BTC, ETH, SOL, BNB and XRP, spot, one slot each."""
    INTERFACE_VERSION = 3
    timeframe = "1d"
    can_short = False
    minimal_roi = {"0": 100.0}  # no profit target
    stoploss = -0.99            # no fixed stop: the model decides when to sell
    trailing_stop = False
    process_only_new_candles = True
    use_exit_signal = True
    startup_candle_count = 400

    PANIC_MAX = 0.5

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        if metadata["pair"] not in TOP5:
            df["hmm_exp"] = np.nan
            df["hmm_panic"] = np.nan
            return df
        refit = (df["date"].dt.day_of_week == 6).to_numpy()  # the Sunday candle; it closes at Monday 00:00 UTC
        exp_ret, p_panic = _regime_signal(df["close"].to_numpy("float64"), refit)
        df["hmm_exp"] = exp_ret
        df["hmm_panic"] = p_panic
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["enter_long"] = ((df["hmm_exp"] > 0) & (df["hmm_panic"] < self.PANIC_MAX) & (df["volume"] > 0)).astype(int)
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["exit_long"] = ((df["hmm_exp"] <= 0) | (df["hmm_panic"] >= self.PANIC_MAX)).astype(int)
        return df

    def custom_stake_amount(self, pair, current_time, current_rate, proposed_stake, min_stake, max_stake,
                            leverage, entry_tag, side, **kwargs) -> float:
        return min(self.wallets.get_total_stake_amount() / len(TOP5), max_stake)
