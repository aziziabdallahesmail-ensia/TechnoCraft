"""Forecasting model zoo — every candidate benchmarked in
`notebooks/02_forecasting_benchmark.ipynb` under the SAME rolling-origin protocol as the
production forecaster (extensions/forecast.py), so the winner can be served as is.

Task: for every merchant, forecast the next 7 days (h = 1..7) of a daily target
(n_tx = transactions, amt_acc = accepted value) from information available at the origin.

Families
* baselines        : last value, seasonal naive (same weekday last week), 7-day mean,
                     28-day median, weekday profile (median level x learned weekday factor)
* statistical      : Holt-Winters ETS (weekly seasonality), Theta, SARIMA — one model per series
* global ML        : Ridge, Random Forest, Extra Trees, XGBoost, LightGBM (L2, Poisson/Tweedie,
                     quantile = current production model), MLP — one model for all merchants
* deep (torch)     : N-BEATS-style MLP, LSTM, GRU, TCN, Transformer, DeepAR (LSTM with a
                     negative-binomial likelihood) — global, multi-horizon, multi-quantile
* ensembles        : mean / median of the best members

Every model sees only days <= origin, is trained on NORMAL days (flagged anomalies are
not targets: we forecast normal activity), and is scored on normal days only.
"""
from __future__ import annotations

import math
import warnings

import numpy as np
import pandas as pd

from .. import config
from . import forecast as F

HIST = 28
H = F.HORIZON
QS = (0.1, 0.5, 0.9)


def panel_of(daily: pd.DataFrame, target: str) -> pd.DataFrame:
    cols = ["merchant_id", "date", "merchant_category", "n_tx", "n_dec", "is_anomaly"]
    if target not in cols:
        cols.append(target)
    return daily[cols].copy()


def protocol(daily: pd.DataFrame):
    """The production backtest origins: 3 calibration/train origins (targets inside the training
    period) and 3 TEST origins (targets inside the test period, 25 Oct - 13 Nov)."""
    dates = sorted(daily.date.unique())
    last = pd.Timestamp(dates[-1])
    train_end = pd.Timestamp(daily[daily.split == "train"].date.max())
    calib = [train_end - pd.Timedelta(days=k) for k in (22, 15, 8)]
    test = [train_end, train_end + pd.Timedelta(days=7), last - pd.Timedelta(days=7)]
    return dict(calib=calib, test=test, train_end=train_end, last=last,
                feature_origins=[pd.Timestamp(d) for d in dates[14:-1]])


# =================================================================== evaluation
def scores(df: pd.DataFrame, target: str) -> dict:
    """df: rows (merchant, date, h) with p50 [p10 p90], actual target, lag_same_dow, is_anomaly."""
    ok = df[(df.is_anomaly == 0) & df[target].notna()]
    y, p = ok[target].to_numpy(float), ok.p50.to_numpy(float)
    naive = ok.lag_same_dow.to_numpy(float)
    mae, mae_n = np.abs(y - p).mean(), np.abs(y - naive).mean()
    net = ok.assign(_p=p).groupby("date").agg(y=(target, "sum"), p=("_p", "sum"))
    out = dict(wape=float(np.abs(y - p).sum() / max(y.sum(), 1e-9)),
               mae=float(mae), rmse=float(np.sqrt(((y - p) ** 2).mean())),
               smape=float(np.mean(2 * np.abs(y - p) / np.maximum(np.abs(y) + np.abs(p), 1e-9))),
               mase_vs_seasonal_naive=float(mae / max(mae_n, 1e-9)),
               bias=float((p - y).sum() / max(y.sum(), 1e-9)),
               network_wape=float(np.abs(net.y - net.p).sum() / max(net.y.sum(), 1e-9)),
               points=int(len(ok)))
    if "p10" in ok and ok.p10.notna().all():
        out["coverage80"] = float(((y >= ok.p10) & (y <= ok.p90)).mean())
        out["pinball"] = float(np.mean([np.mean(np.maximum(q * (y - ok[c]), (q - 1) * (y - ok[c])))
                                        for q, c in zip(QS, ("p10", "p50", "p90"))]))
    return out


def poisson_floor(df: pd.DataFrame, target: str = "n_tx") -> float:
    """WAPE of an ORACLE that knows each day's true Poisson mean (= actual smoothed): E|Y-mu| for
    Y~Poisson(mu), estimated with mu = the actual value. The irreducible noise of daily counts."""
    ok = df[(df.is_anomaly == 0) & df[target].notna()]
    mu = ok[target].to_numpy(float).clip(min=0.5)
    from scipy import stats
    ks = np.arange(0, int(mu.max() * 3 + 30))
    mad = np.array([np.sum(np.abs(ks - m) * stats.poisson.pmf(ks, m)) for m in mu])
    return float(mad.sum() / ok[target].sum())


# =================================================================== feature frame (global ML)
EXTRA = ["lag1", "lag2", "mean3", "std7", "lag_dow2", "dow_profile"]
GFEATS = F.FEATURES + EXTRA


def frame(panel: pd.DataFrame, target: str, origins) -> pd.DataFrame:
    """Production feature rows (forecast._features) + extra recency features."""
    X = F._features(panel, target, origins)
    add = []
    for m, g in panel.groupby("merchant_id"):
        g = g.sort_values("date")
        y = g[target].to_numpy(float)
        ok = g.is_anomaly.to_numpy() == 0
        yc = np.where(ok, y, np.nan)
        pos = {pd.Timestamp(d): i for i, d in enumerate(g.date)}
        dows = g.date.dt.dayofweek.to_numpy()
        for T in origins:
            if T not in pos:
                continue
            t = pos[T]
            hist = yc[: t + 1]
            s = pd.Series(hist)
            lvl = np.nanmedian(hist[-28:]) if np.isfinite(hist[-28:]).any() else 0.0
            prof = {}
            hh, dd = hist[-56:], dows[max(0, t - 55): t + 1]
            for d in range(7):
                v = hh[(dd == d) & np.isfinite(hh)]
                prof[d] = float(np.median(v)) if len(v) else lvl
            for h in range(1, H + 1):
                td = T + pd.Timedelta(days=h)
                j2 = t - 14 + ((h - 1) % 7) + 1
                add.append((m, T, h, s.ffill().iloc[-1] if len(s) else 0, s.ffill().iloc[-2] if len(s) > 1 else 0,
                            float(np.nanmean(hist[-3:])) if np.isfinite(hist[-3:]).any() else lvl,
                            float(np.nanstd(hist[-7:])) if np.isfinite(hist[-7:]).any() else 0,
                            yc[j2] if 0 <= j2 <= t and np.isfinite(yc[j2]) else lvl, prof[td.dayofweek]))
    A = pd.DataFrame(add, columns=["merchant_id", "origin", "h"] + EXTRA)
    X = X.merge(A, on=["merchant_id", "origin", "h"], how="left")
    for c in EXTRA:
        X[c] = X[c].fillna(X.level)
    return X


# =================================================================== model wrappers
class Baseline:
    def __init__(self, col):
        self.col = col

    def fit(self, Xtr, target):
        return self

    def predict(self, X):
        return X[self.col].to_numpy(float)


class GlobalML:
    """Global regressor on log1p(target) - log1p(level) (scale-free across merchants)."""

    def __init__(self, make, quantile=False, feats=None):
        self.make, self.quantile, self.feats = make, quantile, list(feats or GFEATS)

    def fit(self, Xtr, target):
        tr = Xtr.dropna(subset=[target])
        tr = tr[tr.is_anomaly == 0]
        yv = np.log1p(tr[target]) - np.log1p(tr.level)
        if self.quantile:
            self.m = {q: self.make(q).fit(tr[self.feats], yv) for q in QS}
        else:
            self.m = self.make().fit(tr[self.feats], yv)
        return self

    def predict(self, X):
        lv = np.log1p(X.level.to_numpy())
        if self.quantile:
            P = np.vstack([np.clip(np.expm1(self.m[q].predict(X[self.feats]) + lv), 0, None) for q in QS]).T
            P.sort(axis=1)
            return P
        return np.clip(np.expm1(self.m.predict(X[self.feats]) + lv), 0, None)


class GlobalCount:
    """LightGBM with a Poisson / Tweedie objective on the raw count, level as offset feature."""

    def __init__(self, objective):
        self.obj = objective

    def fit(self, Xtr, target):
        import lightgbm as lgb
        tr = Xtr.dropna(subset=[target])
        tr = tr[tr.is_anomaly == 0]
        self.scale = float(tr[target].mean()) if target != "n_tx" else 1.0
        kw = dict(tweedie_variance_power=1.3) if self.obj == "tweedie" else {}
        self.m = lgb.LGBMRegressor(objective=self.obj, n_estimators=400, learning_rate=0.03, num_leaves=15,
                                   min_child_samples=30, subsample=0.8, subsample_freq=1, random_state=config.SEED,
                                   verbose=-1, deterministic=True, force_row_wise=True, n_jobs=1, **kw)
        self.m.fit(tr[GFEATS], tr[target] / self.scale)
        return self

    def predict(self, X):
        return np.clip(self.m.predict(X[GFEATS]) * self.scale, 0, None)


def _lgb(objective="regression", **kw):
    import lightgbm as lgb

    def make(q=None):
        o = dict(objective="quantile", alpha=q) if q is not None else dict(objective=objective)
        return lgb.LGBMRegressor(n_estimators=300, learning_rate=0.03, num_leaves=15, min_child_samples=30,
                                 subsample=0.8, subsample_freq=1, colsample_bytree=0.9, random_state=config.SEED,
                                 verbose=-1, deterministic=True, n_jobs=1, force_row_wise=True, **o, **kw)
    return make


def _xgb(q=None):
    import xgboost as xgb
    o = dict(objective="reg:quantileerror", quantile_alpha=q) if q is not None else {}
    return xgb.XGBRegressor(n_estimators=400, max_depth=4, learning_rate=0.03, subsample=0.8, colsample_bytree=0.9,
                            min_child_weight=10, random_state=config.SEED, n_jobs=1, verbosity=0, **o)


def _sk(name):
    from sklearn.ensemble import ExtraTreesRegressor, RandomForestRegressor
    from sklearn.linear_model import Ridge
    from sklearn.neural_network import MLPRegressor
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return {
        "ridge": lambda: make_pipeline(StandardScaler(), Ridge(alpha=3.0)),
        "rf": lambda: RandomForestRegressor(400, min_samples_leaf=10, max_features=0.6, random_state=config.SEED, n_jobs=1),
        "et": lambda: ExtraTreesRegressor(400, min_samples_leaf=10, max_features=0.6, random_state=config.SEED, n_jobs=1),
        "mlp": lambda: make_pipeline(StandardScaler(), MLPRegressor(hidden_layer_sizes=(64, 32), alpha=1e-2, max_iter=800,
                                                                    early_stopping=True, random_state=config.SEED)),
    }[name]


# ------------------------------------------------------------------- per-series statistical
class PerSeries:
    """One statsmodels model per merchant, fitted on log1p of the normal history (anomalous days
    replaced by the weekday-profile value), forecasting 7 steps ahead."""

    def __init__(self, kind):
        self.kind = kind

    def fit(self, Xtr, target):
        return self

    def run(self, panel, target, T):
        rows = []
        for m, g in panel[panel.date <= T].groupby("merchant_id"):
            g = g.sort_values("date")
            y = g[target].to_numpy(float)
            ok = g.is_anomaly.to_numpy() == 0
            if ok.sum() < 14 or g.date.iloc[-1] != T:
                continue
            s = pd.Series(np.log1p(y))
            s[~ok] = np.nan
            s = s.fillna(s.rolling(14, min_periods=1).median()).fillna(s.median())
            fc = self._fc(s.to_numpy())
            for h in range(1, H + 1):
                rows.append((m, T + pd.Timedelta(days=h), h, max(float(np.expm1(fc[h - 1])), 0.0)))
        return pd.DataFrame(rows, columns=["merchant_id", "date", "h", "p50"])

    def _raw_fc(self, s):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                if self.kind == "ets":
                    from statsmodels.tsa.holtwinters import ExponentialSmoothing
                    return ExponentialSmoothing(s, trend=None, seasonal="add", seasonal_periods=7,
                                                initialization_method="estimated").fit().forecast(H)
                if self.kind == "theta":
                    from statsmodels.tsa.forecasting.theta import ThetaModel
                    return np.asarray(ThetaModel(s, period=7).fit().forecast(H))
                if self.kind == "sarima":
                    from statsmodels.tsa.statespace.sarimax import SARIMAX
                    return SARIMAX(s, order=(1, 0, 1), seasonal_order=(1, 0, 1, 7), trend="c").fit(disp=False).forecast(H)
            except Exception:
                pass
        return np.repeat(np.median(s[-28:]), H)

    def _fc(self, s):
        fc = np.asarray(self._raw_fc(s), float)
        # a diverging fit (seen with SARIMA on value series) must not produce absurd forecasts
        lo, hi = float(np.min(s)) - 1.0, float(np.max(s)) + 1.0
        return np.clip(np.nan_to_num(fc, nan=float(np.median(s[-28:]))), lo, hi)


# ------------------------------------------------------------------- deep (torch)
def windows(panel: pd.DataFrame, target: str, origins, cats=None):
    """Tensors for sequence models. x_hist (n, 28, 3): normalised log target, anomaly mask,
    weekday phase; x_fut (n, 7, 10): target-day weekday one-hot, weekend, holiday, horizon;
    static (n, k): category one-hot + age; y (n, 7) normalised target (nan if unknown/anomalous)."""
    cats = cats or sorted(panel.merchant_category.unique())
    hol = set(config.HOLIDAYS)
    XH, XF, XS, Y, LV, KEY = [], [], [], [], [], []
    for m, g in panel.groupby("merchant_id"):
        g = g.sort_values("date")
        y = g[target].to_numpy(float)
        ok = g.is_anomaly.to_numpy() == 0
        dates = list(pd.to_datetime(g.date))
        pos = {d: i for i, d in enumerate(dates)}
        cat = np.eye(len(cats))[cats.index(g.merchant_category.iloc[0])]
        for T in origins:
            if T not in pos:
                continue
            t = pos[T]
            hv = y[: t + 1][ok[: t + 1]]
            if len(hv) < 7:
                continue
            lvl = float(np.median(hv[-28:]))
            ly = np.log1p(y) - np.log1p(lvl)
            xh = np.zeros((HIST, 3), np.float32)
            for k in range(HIST):
                j = t - (HIST - 1 - k)
                if j >= 0:
                    xh[k] = (ly[j] if ok[j] else 0.0, 1.0 if ok[j] else 0.0, dates[j].dayofweek / 6.0)
            xf = np.zeros((H, 10), np.float32)
            yy = np.full(H, np.nan, np.float32)
            for h in range(1, H + 1):
                td = T + pd.Timedelta(days=h)
                xf[h - 1, td.dayofweek] = 1
                xf[h - 1, 7] = td.dayofweek in config.WEEKEND_DOW
                xf[h - 1, 8] = td.strftime("%Y-%m-%d") in hol
                xf[h - 1, 9] = h / H
                j = pos.get(td)
                if j is not None and ok[j]:
                    yy[h - 1] = ly[j]
            XH.append(xh)
            XF.append(xf)
            XS.append(np.concatenate([cat, [min((T - dates[0]).days, 120) / 120]]).astype(np.float32))
            Y.append(yy)
            LV.append(lvl)
            KEY.append((m, T))
    return dict(xh=np.array(XH), xf=np.array(XF), xs=np.array(XS), y=np.array(Y), level=np.array(LV), key=KEY, cats=cats)


def _nets(kind, n_static):
    import torch
    nn = torch.nn
    hid = 64

    class Head(nn.Module):
        """Combines a history encoding with future covariates -> 7 x 3 quantiles (or NB params)."""

        def __init__(self, enc_dim, out=3):
            super().__init__()
            self.f = nn.Sequential(nn.Linear(enc_dim + 10 + n_static, hid), nn.GELU(), nn.Dropout(0.1),
                                   nn.Linear(hid, hid), nn.GELU(), nn.Linear(hid, out))

        def forward(self, enc, xf, xs):
            e = enc.unsqueeze(1).expand(-1, xf.shape[1], -1)
            s = xs.unsqueeze(1).expand(-1, xf.shape[1], -1)
            return self.f(torch.cat([e, xf, s], -1))

    class NBeats(nn.Module):
        """N-BEATS-style: stacked residual MLP blocks on the flattened history (backcast/forecast)."""

        def __init__(self, out=3):
            super().__init__()
            d = HIST * 3
            self.blocks = nn.ModuleList([nn.Sequential(nn.Linear(d, 128), nn.ReLU(), nn.Linear(128, 128), nn.ReLU(),
                                                       nn.Linear(128, d + hid)) for _ in range(3)])
            self.head = Head(hid, out)

        def forward(self, xh, xf, xs):
            x = xh.flatten(1)
            fc = 0
            for b in self.blocks:
                o = b(x)
                x = x - o[:, :x.shape[1]]
                fc = fc + o[:, x.shape[1]:]
            return self.head(fc, xf, xs)

    class RNN(nn.Module):
        def __init__(self, cell, out=3):
            super().__init__()
            self.rnn = getattr(nn, cell)(3, hid, num_layers=2, batch_first=True, dropout=0.1)
            self.head = Head(hid, out)

        def forward(self, xh, xf, xs):
            o, _ = self.rnn(xh)
            return self.head(o[:, -1], xf, xs)

    class TCN(nn.Module):
        def __init__(self, out=3):
            super().__init__()
            layers, c = [], 3
            for dil in (1, 2, 4, 8):
                layers += [nn.Conv1d(c, 32, 3, padding=2 * dil, dilation=dil), nn.GELU()]
                c = 32
            self.conv = nn.Sequential(*layers)
            self.head = Head(32, out)

        def forward(self, xh, xf, xs):
            z = self.conv(xh.transpose(1, 2))[:, :, :HIST]   # causal crop
            return self.head(z[:, :, -1], xf, xs)

    class TransformerF(nn.Module):
        def __init__(self, out=3):
            super().__init__()
            self.inp = nn.Linear(3, 32)
            self.pos = nn.Parameter(torch.randn(1, HIST, 32) * 0.02)
            layer = nn.TransformerEncoderLayer(32, 4, 64, dropout=0.1, batch_first=True)
            self.enc = nn.TransformerEncoder(layer, 2)
            self.head = Head(32, out)

        def forward(self, xh, xf, xs):
            z = self.enc(self.inp(xh) + self.pos)
            return self.head(z.mean(1), xf, xs)

    return {"nbeats": NBeats, "lstm": lambda: RNN("LSTM"), "gru": lambda: RNN("GRU"), "tcn": TCN,
            "transformer": TransformerF, "deepar": lambda: RNN("LSTM", out=2)}[kind]()


class DeepForecaster:
    """Global multi-horizon network, quantile (pinball) loss — or, for DeepAR, a negative-binomial
    likelihood on the count scale — trained on windows whose targets are known at the origin."""
    epochs, lr, bs = 40, 2e-3, 256

    def __init__(self, kind):
        self.kind = kind

    def fit_windows(self, W):
        import torch
        from ..pipeline.zoo import seed_all
        seed_all()
        self.net = _nets(self.kind, W["xs"].shape[1])
        t = lambda a: torch.as_tensor(a, dtype=torch.float32)
        xh, xf, xs, y, lv = t(W["xh"]), t(W["xf"]), t(W["xs"]), t(W["y"]), t(W["level"])
        opt = torch.optim.AdamW(self.net.parameters(), lr=self.lr, weight_decay=1e-4)
        g = torch.Generator().manual_seed(config.SEED)
        n = len(xh)
        q = torch.tensor(QS)
        for _ in range(self.epochs):
            self.net.train()
            for idx in torch.randperm(n, generator=g).split(self.bs):
                out = self.net(xh[idx], xf[idx], xs[idx])
                yy = y[idx]
                m = ~torch.isnan(yy)
                if not m.any():
                    continue
                if self.kind == "deepar":
                    loss = self._nb_nll(out, yy, lv[idx], m)
                else:
                    e = torch.nan_to_num(yy).unsqueeze(-1) - out
                    pin = torch.maximum(q * e, (q - 1) * e).mean(-1)
                    loss = pin[m].mean()
                opt.zero_grad()
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.net.parameters(), 2.0)
                opt.step()
        self.net.eval()
        return self

    @staticmethod
    def _nb_params(out, lv):
        import torch
        mu = (torch.log1p(lv).unsqueeze(1) + out[..., 0]).clamp(max=20).exp() - 1
        mu = mu.clamp(min=1e-3)
        alpha = torch.nn.functional.softplus(out[..., 1]) + 1e-3
        return mu, alpha

    def _nb_nll(self, out, yy, lv, m):
        import torch
        mu, a = self._nb_params(out, lv)
        cnt = (torch.expm1(torch.nan_to_num(yy) + torch.log1p(lv).unsqueeze(1))).clamp(min=0).round()
        r = 1 / a
        ll = (torch.lgamma(cnt + r) - torch.lgamma(r) - torch.lgamma(cnt + 1)
              + r * torch.log(r / (r + mu)) + cnt * torch.log(mu / (r + mu)))
        return -ll[m].mean()

    def predict_windows(self, W):
        import torch
        t = lambda a: torch.as_tensor(a, dtype=torch.float32)
        with torch.no_grad():
            out = self.net(t(W["xh"]), t(W["xf"]), t(W["xs"]))
        lv = W["level"]
        if self.kind == "deepar":
            from scipy import stats
            mu, a = self._nb_params(out, t(lv))
            mu, a = mu.numpy(), a.numpy()
            r = 1 / a
            P = np.stack([stats.nbinom.ppf(q, r, r / (r + mu)) for q in QS], -1)
            P[..., 1] = mu   # point forecast = mean
            return np.clip(P, 0, None)
        P = np.expm1(out.numpy() + np.log1p(lv)[:, None, None])
        P.sort(axis=-1)
        return np.clip(P, 0, None)


# ------------------------------------------------------------------- foundation model (zero-shot)
class Foundation:
    """Timestral-209M (Mistral AI, 2026), a pre-trained time-series foundation model used ZERO-SHOT:
    no training on our data at all — each merchant's normal history up to the origin is the context
    (anomalous days passed as NaN = missing), 7 days are forecast with quantiles P10/P50/P90.
    Weights: huggingface.co/mistralai/Timestral-209M, "Modified MIT" licence, attribution
    "2026 - Mistral AI". Code: github.com/mistralai/timestral (pinned commit in requirements)."""
    repo = "mistralai/Timestral-209M"
    _model = None

    @classmethod
    def model(cls):
        if cls._model is None:
            import torch
            from timestral import TimestralForecaster
            torch.manual_seed(config.SEED)
            cls._model = TimestralForecaster.from_pretrained(cls.repo, device="cpu")
        return cls._model

    def fit(self, Xtr, target):
        return self

    def run(self, panel, target, T, merchants=None):
        import torch
        p = panel[panel.date <= T]
        if merchants is not None:
            p = p[p.merchant_id.isin(merchants)]
        dates = pd.date_range(p.date.min(), T)
        val = p.assign(v=np.where(p.is_anomaly == 0, p[target], np.nan)).pivot(index="merchant_id", columns="date", values="v")
        val = val.reindex(columns=dates)
        ctx = val.to_numpy(float)
        keep = np.isfinite(ctx).sum(1) >= 7          # same rule as every other model: >= 7 normal days
        ctx, mer = ctx[keep], val.index[keep]
        if not len(ctx):
            return pd.DataFrame(columns=["merchant_id", "date", "h", "p10", "p50", "p90"])
        with torch.no_grad():
            f = self.model().forecast(ctx, prediction_length=H)
        q = {qq: np.asarray(f.quantile(qq), float).reshape(len(ctx), H) for qq in QS}
        rows = [(m, T + pd.Timedelta(days=h + 1), h + 1, q[0.1][i, h], q[0.5][i, h], q[0.9][i, h])
                for i, m in enumerate(mer) for h in range(H)]
        out = pd.DataFrame(rows, columns=["merchant_id", "date", "h", "p10", "p50", "p90"])
        P = np.sort(out[["p10", "p50", "p90"]].clip(lower=0).to_numpy(), axis=1)
        out[["p10", "p50", "p90"]] = P
        return out


def available(name: str) -> bool:
    """A foundation model needs its package + weights; everything else is always available."""
    if REGISTRY[name][0] != "foundation":
        return True
    try:
        Foundation.model()
        return True
    except Exception:
        return False


# =================================================================== registry
REGISTRY = {
    "naive_last":         ("baseline", lambda: Baseline("lag1")),
    "seasonal_naive":     ("baseline", lambda: Baseline("lag_same_dow")),
    "mean_7d":            ("baseline", lambda: Baseline("mean7")),
    "median_28d":         ("baseline", lambda: Baseline("median28")),
    "weekday_profile":    ("baseline", lambda: Baseline("dow_profile")),
    "ets_holt_winters":   ("statistical", lambda: PerSeries("ets")),
    "theta":              ("statistical", lambda: PerSeries("theta")),
    "sarima":             ("statistical", lambda: PerSeries("sarima")),
    "ridge":              ("global ML", lambda: GlobalML(_sk("ridge"))),
    "random_forest":      ("global ML", lambda: GlobalML(_sk("rf"))),
    "extra_trees":        ("global ML", lambda: GlobalML(_sk("et"))),
    "mlp":                ("global ML", lambda: GlobalML(_sk("mlp"))),
    "xgboost":            ("global ML", lambda: GlobalML(_xgb)),
    "xgboost_quantile":   ("global ML", lambda: GlobalML(_xgb, quantile=True)),
    "lightgbm":           ("global ML", lambda: GlobalML(_lgb())),
    "lightgbm_poisson":   ("global ML", lambda: GlobalCount("poisson")),
    "lightgbm_tweedie":   ("global ML", lambda: GlobalCount("tweedie")),
    # identical to the production model of extensions/forecast.py (same features, same hyper-parameters)
    "lightgbm_quantile":  ("global ML", lambda: GlobalML(_lgb(), quantile=True, feats=F.FEATURES)),
    "nbeats":             ("deep", lambda: DeepForecaster("nbeats")),
    "lstm":               ("deep", lambda: DeepForecaster("lstm")),
    "gru":                ("deep", lambda: DeepForecaster("gru")),
    "tcn":                ("deep", lambda: DeepForecaster("tcn")),
    "transformer":        ("deep", lambda: DeepForecaster("transformer")),
    "deepar":             ("deep", lambda: DeepForecaster("deepar")),
    "timestral_zero_shot": ("foundation", lambda: Foundation()),
}


def run_origin(name: str, panel: pd.DataFrame, target: str, Xall: pd.DataFrame, T: pd.Timestamp,
               fit_origins, train_merchants=None, test_merchants=None) -> pd.DataFrame:
    """Train `name` on information <= T, forecast origin T. Returns rows (merchant, date, h, p50[, p10, p90]).
    train_merchants: global models are trained on these merchants only (leave-merchants-out validation);
    test_merchants: only these merchants are forecast. Local / zero-shot models never use other merchants."""
    mdl = REGISTRY[name][1]()
    Xte = Xall[Xall.origin == T]
    if test_merchants is not None:
        Xte = Xte[Xte.merchant_id.isin(test_merchants)]
    in_train = (lambda df: df) if train_merchants is None else (lambda df: df[df.merchant_id.isin(train_merchants)])
    if isinstance(mdl, (PerSeries, Foundation)):
        out = mdl.run(panel, target, T)
        return Xte.merge(out, on=["merchant_id", "date", "h"], how="inner")
    if isinstance(mdl, DeepForecaster):
        tr_or = [o for o in fit_origins if o < T]
        cats = sorted(panel.merchant_category.unique())
        Wtr = windows(in_train(panel[panel.date <= T]), target, tr_or, cats)
        mdl.fit_windows(Wtr)
        Wte = windows(panel if test_merchants is None else panel[panel.merchant_id.isin(test_merchants)], target, [T], cats)
        P = mdl.predict_windows(Wte)
        rows = [(m, To + pd.Timedelta(days=h + 1), h + 1, *P[i, h]) for i, (m, To) in enumerate(Wte["key"]) for h in range(H)]
        out = pd.DataFrame(rows, columns=["merchant_id", "date", "h", "p10", "p50", "p90"])
        return Xte.merge(out, on=["merchant_id", "date", "h"], how="inner")
    mdl.fit(in_train(Xall[Xall.date <= T]), target)
    P = mdl.predict(Xte)
    if P.ndim == 2:
        return Xte.assign(p10=P[:, 0], p50=P[:, 1], p90=P[:, 2])
    return Xte.assign(p50=P)


def backtest(name: str, daily: pd.DataFrame, target: str, Xall=None, panel=None) -> pd.DataFrame:
    proto = protocol(daily)
    panel = panel_of(daily, target) if panel is None else panel
    Xall = frame(panel, target, proto["feature_origins"]) if Xall is None else Xall
    out = []
    for fold, origins in (("train", proto["calib"]), ("test", proto["test"])):
        for T in origins:
            out.append(run_origin(name, panel, target, Xall, T, proto["feature_origins"]).assign(fold=fold))
    return pd.concat(out, ignore_index=True)
