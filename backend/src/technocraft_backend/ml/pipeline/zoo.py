"""Anomaly-detection model zoo — every candidate benchmarked in
`notebooks/01_anomaly_detection_benchmark.ipynb`, under ONE protocol, with ONE code path
shared by the notebook and the backend (the model selected there is the model served here).

Families
* statistical      : per-merchant k-sigma, robust MAD z-score
* classical (unsup): PCA reconstruction, robust Mahalanobis (MCD), Isolation Forest, LOF,
                     One-Class SVM, k-NN distance, HBOS, ECOD
* deep (unsup)     : AutoEncoder, Variational AutoEncoder (VAE), Deep SVDD, RealNVP normalizing
                     flow, LSTM sequence AutoEncoder, Transformer sequence AutoEncoder
* semi-supervised  : DevNet (deviation network, Pang et al. 2019), Deep SAD (Ruff et al. 2020)
* supervised       : Logistic regression, Random Forest, Extra Trees, XGBoost, LightGBM, MLP
* hybrid           : the statistical evidence engine, alone and with a deep model plugged in as
                     one more evidence source (conformal p-value -> -log10 p), then the same
                     hysteresis decision layer.

All unsupervised / one-class models are fitted on NORMAL training-period days of TRAINING
merchants only; supervised ones on the labelled days of training merchants only.
Every score is turned into evidence with a conformal p-value against the training-normal
score distribution, so all models share the same threshold grid.
"""
from __future__ import annotations

import math
import random

import numpy as np
import pandas as pd

from .. import config
from . import model as M

# ----------------------------------------------------------------- feature sets
RAW = ["n_tx", "n_acc", "n_dec", "n_can", "n_ref", "amt_acc", "amt_max", "n_cards", "active_hours",
       "max_gap_h", "dow", "dec_rate", "can_rate", "log_amt"]
# engine residuals: observed vs expected (label-free baselines), scale-free across merchants
RESID = ["lr_n", "lr_amt", "z_ticket_c", "dec_excess", "can_excess", "ref_excess", "active_ratio",
         "cards_ratio", "z_amount_c", "gap_ratio", "drift_c"]
EVID = M.EV_COLS + M.WIN_COLS + ["e_sys"]
HYBRID = RESID + EVID
FEATURE_SETS = {"raw": RAW, "resid": RESID, "evid": EVID, "hybrid": HYBRID}
SEQ_LEN = 7


def prepare(r: pd.DataFrame) -> pd.DataFrame:
    r = r.copy()
    r["dec_rate"] = r.n_dec / r.n_tx.clip(lower=1)
    r["can_rate"] = r.n_can / r.n_tx.clip(lower=1)
    r["log_amt"] = np.log1p(r.amt_acc)
    r["z_amount_c"] = r.z_amount.clip(-6, 6).fillna(0)
    r["gap_ratio"] = r.max_gap_h / 24.0
    r["drift_c"] = np.log(r.drift_ratio.fillna(1.0).clip(0.05, 20))
    for c in HYBRID:
        r[c] = r[c].astype(float).fillna(0.0)
    return r.sort_values(["merchant_id", "date"]).reset_index(drop=True)


def sequences(r: pd.DataFrame, feats: list[str], L: int = SEQ_LEN) -> np.ndarray:
    """(n_rows, L, n_feats): the L days ending at each merchant-day (zero-padded at onboarding)."""
    X = r[feats].to_numpy(float)
    out = np.zeros((len(r), L, len(feats)), dtype=np.float32)
    mer = r.merchant_id.to_numpy()
    for i in range(len(r)):
        for k in range(L):
            j = i - (L - 1 - k)
            if j >= 0 and mer[j] == mer[i]:
                out[i, k] = X[j]
    return out


def seed_all(seed: int = config.SEED):
    random.seed(seed)
    np.random.seed(seed)
    try:
        import torch
        torch.manual_seed(seed)
        torch.set_num_threads(1)
        torch.use_deterministic_algorithms(True, warn_only=True)
    except ImportError:
        pass


class _Scaler:
    """Robust scaler (median / IQR) fitted on training normals, with clipping for heavy tails."""

    def fit(self, X):
        self.med = np.median(X, axis=0)
        iqr = np.subtract(*np.percentile(X, [75, 25], axis=0))
        self.s = np.where(iqr > 1e-9, iqr, np.where(X.std(axis=0) > 1e-9, X.std(axis=0), 1.0))
        return self

    def __call__(self, X):
        return np.clip((X - self.med) / self.s, -20, 20)


# =================================================================== classical
class SkWrap:
    def __init__(self, make, how="neg_score_samples"):
        self.make, self.how = make, how

    def fit(self, X, y=None):
        self.m = self.make()
        self.m.fit(X) if y is None else self.m.fit(X, y)
        return self

    def score(self, X):
        if self.how == "neg_score_samples":
            return -self.m.score_samples(X)
        if self.how == "neg_decision":
            return -self.m.decision_function(X)
        if self.how == "proba":
            return self.m.predict_proba(X)[:, 1]
        raise ValueError(self.how)


class PCARecon:
    def fit(self, X, y=None):
        from sklearn.decomposition import PCA
        k = max(1, int(0.5 * X.shape[1]))
        self.p = PCA(n_components=k, random_state=config.SEED).fit(X)
        return self

    def score(self, X):
        return ((X - self.p.inverse_transform(self.p.transform(X))) ** 2).sum(1)


class KNNDist:
    def fit(self, X, y=None):
        from sklearn.neighbors import NearestNeighbors
        self.nn = NearestNeighbors(n_neighbors=10).fit(X)
        return self

    def score(self, X):
        return self.nn.kneighbors(X)[0].mean(1)


class HBOS:
    def fit(self, X, y=None, bins=20):
        self.edges, self.dens = [], []
        for j in range(X.shape[1]):
            h, e = np.histogram(X[:, j], bins=bins)
            self.edges.append(e)
            self.dens.append((h + 1) / (h.sum() + bins))
        return self

    def score(self, X):
        s = np.zeros(len(X))
        for j, (e, d) in enumerate(zip(self.edges, self.dens)):
            idx = np.clip(np.searchsorted(e, X[:, j]) - 1, 0, len(d) - 1)
            outside = (X[:, j] < e[0]) | (X[:, j] > e[-1])
            s += -np.log(np.where(outside, d.min() / 10, d[idx]))
        return s


class ECOD:
    """Empirical-CDF outlier detection (Li et al. 2022): tail probabilities per dimension."""

    def fit(self, X, y=None):
        self.ref = np.sort(X, axis=0)
        return self

    def score(self, X):
        n = len(self.ref)
        s = np.zeros(len(X))
        for j in range(X.shape[1]):
            lo = (np.searchsorted(self.ref[:, j], X[:, j], side="right") + 1) / (n + 1)
            hi = (n - np.searchsorted(self.ref[:, j], X[:, j], side="left") + 1) / (n + 1)
            s += -np.log(np.minimum(lo, hi))
        return s


class KSigma:
    """Per-merchant k-sigma on count / value / rejection rate (works on the frame directly)."""
    needs_frame = True

    def fit(self, r, y=None):
        return self

    def score(self, r):
        z = []
        for c in ["n_tx", "amt_acc", "dec_rate"]:
            g = r.groupby("merchant_id")[c]
            z.append(((r[c] - g.transform("mean")) / g.transform("std").replace(0, np.nan)).abs().fillna(0))
        return np.max(np.vstack(z), axis=0)


class RobustZ:
    """Max absolute robust z over the engine residuals (median / MAD of training normals)."""

    def fit(self, X, y=None):
        self.med = np.median(X, 0)
        self.mad = np.median(np.abs(X - self.med), 0) * 1.4826 + 1e-6
        return self

    def score(self, X):
        return np.abs((X - self.med) / self.mad).max(1)


# =================================================================== deep (torch)
def _torch():
    import torch
    return torch


class _TorchBase:
    epochs, lr, bs, wd = 150, 2e-3, 128, 1e-5

    def _loader(self, *arrs):
        torch = _torch()
        g = torch.Generator().manual_seed(config.SEED)
        ds = torch.utils.data.TensorDataset(*[torch.as_tensor(a, dtype=torch.float32) for a in arrs])
        return torch.utils.data.DataLoader(ds, batch_size=self.bs, shuffle=True, generator=g)

    def _train(self, loss_fn, *arrs):
        torch = _torch()
        opt = torch.optim.AdamW(self.net.parameters(), lr=self.lr, weight_decay=self.wd)
        dl = self._loader(*arrs)
        self.history = []
        for _ in range(self.epochs):
            tot = 0.0
            self.net.train()
            for b in dl:
                opt.zero_grad()
                loss = loss_fn(*b)
                loss.backward()
                torch.nn.utils.clip_grad_norm_(self.net.parameters(), 5.0)
                opt.step()
                tot += loss.item() * len(b[0])
            self.history.append(tot / len(arrs[0]))
        self.net.eval()

    def _t(self, X):
        return _torch().as_tensor(np.asarray(X), dtype=_torch().float32)


def _mlp(i, hidden, o, act="gelu", drop=0.0):
    nn = _torch().nn
    A = {"gelu": nn.GELU, "relu": nn.ReLU, "tanh": nn.Tanh}[act]
    layers, d = [], i
    for h in hidden:
        layers += [nn.Linear(d, h), nn.LayerNorm(h), A()] + ([nn.Dropout(drop)] if drop else [])
        d = h
    layers.append(nn.Linear(d, o))
    return nn.Sequential(*layers)


class AutoEncoder(_TorchBase):
    def fit(self, X, y=None):
        seed_all()
        torch = _torch()
        d = X.shape[1]
        self.net = torch.nn.Sequential(_mlp(d, [32, 16], 4), _mlp(4, [16, 32], d))
        self._train(lambda x: ((self.net(x + 0.05 * torch.randn_like(x)) - x) ** 2).mean(), X)  # denoising
        return self

    def score(self, X):
        with _torch().no_grad():
            x = self._t(X)
            return ((self.net(x) - x) ** 2).mean(1).numpy()


class VAE(_TorchBase):
    """beta-VAE; anomaly score = negative ELBO (reconstruction NLL + beta * KL), averaged over draws."""
    latent, beta = 4, 0.5

    def fit(self, X, y=None):
        seed_all()
        torch = _torch()
        d = X.shape[1]
        self.enc = _mlp(d, [64, 32], 2 * self.latent)
        self.dec = _mlp(self.latent, [32, 64], d)
        self.log_sigma = torch.nn.Parameter(torch.zeros(d))
        self.net = torch.nn.ModuleList([self.enc, self.dec])
        self.net.register_parameter("log_sigma", self.log_sigma)
        self._train(lambda x: self._nelbo(x, sample=True).mean(), X)
        return self

    def _nelbo(self, x, sample):
        torch = _torch()
        mu, lv = self.enc(x).chunk(2, dim=1)
        lv = lv.clamp(-8, 8)
        z = mu + torch.exp(0.5 * lv) * torch.randn_like(mu) if sample else mu
        xh = self.dec(z)
        ls = self.log_sigma.clamp(-3, 3)
        nll = (0.5 * ((x - xh) / torch.exp(ls)) ** 2 + ls).sum(1)
        kl = -0.5 * (1 + lv - mu ** 2 - lv.exp()).sum(1)
        return nll + self.beta * kl

    def score(self, X):
        torch = _torch()
        seed_all()
        with torch.no_grad():
            x = self._t(X)
            return torch.stack([self._nelbo(x, sample=True) for _ in range(16)]).mean(0).numpy()


class DeepSVDD(_TorchBase):
    """One-class Deep SVDD (Ruff et al. 2018): map normals into a minimum-volume hypersphere."""
    rep = 8

    def _net(self, d):
        # plain bias-free MLP: LayerNorm's affine shift would let the sphere collapse to a constant
        nn = _torch().nn
        return nn.Sequential(nn.Linear(d, 32, bias=False), nn.LeakyReLU(0.1), nn.Linear(32, 16, bias=False),
                             nn.LeakyReLU(0.1), nn.Linear(16, self.rep, bias=False))

    def fit(self, X, y=None):
        seed_all()
        torch = _torch()
        self.net = self._net(X.shape[1])
        self.wd = 1e-4
        with torch.no_grad():
            c = self.net(self._t(X)).mean(0)
            c[(c.abs() < 0.1)] = 0.1
        self.c = c
        self._fit_loss(X, y)
        return self

    def _fit_loss(self, X, y):
        self._train(lambda x: ((self.net(x) - self.c) ** 2).sum(1).mean(), X)

    def score(self, X):
        with _torch().no_grad():
            return ((self.net(self._t(X)) - self.c) ** 2).sum(1).numpy()


class DeepSAD(DeepSVDD):
    """Deep SAD (Ruff et al. 2020): Deep SVDD + the few labelled anomalies pushed OUT of the sphere."""
    supervised, eta = True, 1.0

    def _fit_loss(self, X, y):
        lab = np.where(y == 1, -1.0, 1.0)

        def loss(x, t):
            d = ((self.net(x) - self.c) ** 2).sum(1)
            return torch_where(t > 0, d, self.eta * (d + 1e-6) ** -1).mean()
        torch_where = _torch().where
        self._train(loss, X, lab)


class DevNet(_TorchBase):
    """Deviation network (Pang et al., KDD 2019): end-to-end anomaly scoring with a few labelled
    anomalies; scores of unlabelled data are pulled to a N(0,1) reference prior, labelled anomalies
    pushed at least `margin` standard deviations above it."""
    supervised, margin = True, 5.0

    def fit(self, X, y):
        seed_all()
        torch = _torch()
        self.net = _mlp(X.shape[1], [64, 32], 1, act="relu", drop=0.1)
        ref = torch.randn(5000)
        mu, sd = ref.mean(), ref.std()
        pos = np.where(y == 1)[0]
        # oversample the few anomalies so that every batch sees some
        rep = max(1, int(0.15 * len(X) / max(len(pos), 1)))
        Xb = np.concatenate([X] + [X[pos]] * rep)
        yb = np.concatenate([y] + [y[pos]] * rep).astype(float)

        def loss(x, t):
            dev = (self.net(x).squeeze(1) - mu) / sd
            return ((1 - t) * dev.abs() + t * torch.clamp(self.margin - dev, min=0)).mean()
        self.epochs = 80
        self._train(loss, Xb, yb)
        return self

    def score(self, X):
        with _torch().no_grad():
            return self.net(self._t(X)).squeeze(1).numpy()


class RealNVP(_TorchBase):
    """Normalizing flow (Dinh et al. 2017): exact log-likelihood of normal days; score = -log p(x)."""
    n_layers = 6

    def fit(self, X, y=None):
        seed_all()
        torch = _torch()
        d = X.shape[1]
        self.masks = [torch.tensor([(i + k) % 2 for i in range(d)], dtype=torch.float32) for k in range(self.n_layers)]
        self.s = torch.nn.ModuleList([_mlp(d, [64], d, act="tanh") for _ in self.masks])
        self.t = torch.nn.ModuleList([_mlp(d, [64], d, act="relu") for _ in self.masks])
        self.net = torch.nn.ModuleList([self.s, self.t])
        self.epochs, self.lr = 200, 1e-3
        self._train(lambda x: -self._logp(x + 0.02 * torch.randn_like(x)).mean(), X)
        return self

    def _logp(self, x):
        torch = _torch()
        logdet = torch.zeros(len(x))
        z = x
        for m, s, t in zip(self.masks, self.s, self.t):
            zm = z * m
            sv = torch.tanh(s(zm)) * (1 - m)
            z = zm + (1 - m) * (z * torch.exp(sv) + t(zm))
            logdet = logdet + sv.sum(1)
        return -0.5 * (z ** 2).sum(1) - 0.5 * z.shape[1] * math.log(2 * math.pi) + logdet

    def score(self, X):
        with _torch().no_grad():
            return (-self._logp(self._t(X))).numpy()


class _SeqAE(_TorchBase):
    """Sequence autoencoder over the last 7 days; score = error on the CURRENT day (weighted) +
    window error, so the model judges today in the context of the recent trajectory."""
    is_seq = True
    epochs = 120

    def fit(self, X, y=None):
        seed_all()
        self.net = self._build(X.shape[2])
        self._train(lambda x: self._err(x).mean(), X)
        return self

    def _err(self, x):
        e = ((self.net(x) - x) ** 2).mean(2)
        return 0.5 * e.mean(1) + 0.5 * e[:, -1]

    def score(self, X):
        with _torch().no_grad():
            return self._err(self._t(X)).numpy()


def _lstm_ae(d, h=32, z=8):
    nn = _torch().nn

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.enc = nn.LSTM(d, h, batch_first=True)
            self.bott = nn.Linear(h, z)
            self.up = nn.Linear(z, h)
            self.dec = nn.LSTM(h, h, batch_first=True)
            self.out = nn.Linear(h, d)

        def forward(self, x):
            _, (hn, _) = self.enc(x)
            code = self.up(self.bott(hn[-1]))
            rep = code.unsqueeze(1).repeat(1, x.shape[1], 1)
            o, _ = self.dec(rep)
            return self.out(o)
    return Net()


def _transformer_ae(d, dm=32, L=SEQ_LEN):
    torch = _torch()
    nn = torch.nn

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            self.inp = nn.Linear(d, dm)
            self.pos = nn.Parameter(torch.randn(1, L, dm) * 0.02)
            layer = nn.TransformerEncoderLayer(dm, nhead=4, dim_feedforward=64, dropout=0.1, batch_first=True)
            self.enc = nn.TransformerEncoder(layer, num_layers=2)
            self.bott = nn.Sequential(nn.Linear(dm, 4), nn.GELU(), nn.Linear(4, dm))  # information bottleneck
            self.out = nn.Linear(dm, d)

        def forward(self, x):
            h = self.enc(self.inp(x) + self.pos)
            return self.out(self.bott(h))
    return Net()


class LSTMAE(_SeqAE):
    def _build(self, d):
        return _lstm_ae(d)


class TransformerAE(_SeqAE):
    def _build(self, d):
        return _transformer_ae(d)


# =================================================================== supervised
def _supervised(name):
    from sklearn.ensemble import ExtraTreesClassifier, RandomForestClassifier
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    if name == "logreg":
        return lambda: LogisticRegression(C=0.3, class_weight="balanced", max_iter=2000)
    if name == "rf":
        return lambda: RandomForestClassifier(400, min_samples_leaf=2, class_weight="balanced_subsample",
                                              random_state=config.SEED, n_jobs=1)
    if name == "extratrees":
        return lambda: ExtraTreesClassifier(400, min_samples_leaf=2, class_weight="balanced",
                                            random_state=config.SEED, n_jobs=1)
    if name == "mlp":
        return lambda: MLPClassifier(hidden_layer_sizes=(32, 16), alpha=1e-2, max_iter=1500, random_state=config.SEED)
    if name == "xgboost":
        import xgboost as xgb
        return lambda: xgb.XGBClassifier(n_estimators=300, max_depth=3, learning_rate=0.05, subsample=0.8,
                                         colsample_bytree=0.8, scale_pos_weight=50, random_state=config.SEED,
                                         n_jobs=1, verbosity=0)
    if name == "lightgbm":
        import lightgbm as lgb
        return lambda: lgb.LGBMClassifier(n_estimators=200, learning_rate=0.05, num_leaves=7, min_child_samples=5,
                                          class_weight="balanced", random_state=config.SEED, verbose=-1,
                                          deterministic=True, force_row_wise=True, n_jobs=1)
    raise KeyError(name)


class Supervised(SkWrap):
    supervised = True

    def __init__(self, name):
        super().__init__(_supervised(name), how="proba")


# =================================================================== registry
def _sk(make, how="neg_score_samples"):
    return lambda: SkWrap(make, how)


def _iforest():
    from sklearn.ensemble import IsolationForest
    return IsolationForest(n_estimators=400, max_samples=256, random_state=config.SEED)


def _lof():
    from sklearn.neighbors import LocalOutlierFactor
    return LocalOutlierFactor(n_neighbors=20, novelty=True)


def _ocsvm():
    from sklearn.svm import OneClassSVM
    return OneClassSVM(nu=0.02, gamma="scale")


def _mcd():
    from sklearn.covariance import MinCovDet
    return MinCovDet(random_state=config.SEED, support_fraction=0.9)


class MCD(SkWrap):
    def __init__(self):
        super().__init__(_mcd)

    def score(self, X):
        return self.m.mahalanobis(X)


# name -> (family, factory, feature set)
REGISTRY = {
    "k_sigma":          ("statistical", KSigma, "raw"),
    "robust_z":         ("statistical", RobustZ, "resid"),
    "pca_recon":        ("classical", PCARecon, "hybrid"),
    "mahalanobis_mcd":  ("classical", MCD, "resid"),
    "isolation_forest": ("classical", _sk(_iforest), "hybrid"),
    "lof":              ("classical", _sk(_lof), "hybrid"),
    "one_class_svm":    ("classical", _sk(_ocsvm, "neg_decision"), "hybrid"),
    "knn":              ("classical", KNNDist, "hybrid"),
    "hbos":             ("classical", HBOS, "hybrid"),
    "ecod":             ("classical", ECOD, "hybrid"),
    "autoencoder":      ("deep", AutoEncoder, "hybrid"),
    "vae":              ("deep", VAE, "hybrid"),
    "deep_svdd":        ("deep", DeepSVDD, "hybrid"),
    "realnvp_flow":     ("deep", RealNVP, "hybrid"),
    "lstm_ae":          ("deep-sequence", LSTMAE, "resid"),
    "transformer_ae":   ("deep-sequence", TransformerAE, "resid"),
    "devnet":           ("semi-supervised", DevNet, "hybrid"),
    "deep_sad":         ("semi-supervised", DeepSAD, "hybrid"),
    "logreg":           ("supervised", lambda: Supervised("logreg"), "hybrid"),
    "random_forest":    ("supervised", lambda: Supervised("rf"), "hybrid"),
    "extra_trees":      ("supervised", lambda: Supervised("extratrees"), "hybrid"),
    "xgboost":          ("supervised", lambda: Supervised("xgboost"), "hybrid"),
    "lightgbm":         ("supervised", lambda: Supervised("lightgbm"), "hybrid"),
    "mlp":              ("supervised", lambda: Supervised("mlp"), "hybrid"),
}


def fit_rows(r: pd.DataFrame, train_merchants=None) -> np.ndarray:
    """Training rows: training period, past cold start, (optionally) training merchants only."""
    m = (r.split == "train") & (r.baseline_mode != "cold_start")
    if train_merchants is not None:
        m &= r.merchant_id.isin(train_merchants)
    return m.to_numpy()


def fit_score(name: str, r: pd.DataFrame, train_merchants=None):
    """Fit model `name` on training merchants, return (raw score for every row of r, fitted model).
    Unsupervised models see NORMAL training days only (labels of held-out merchants never used)."""
    fam, factory, fs = REGISTRY[name]
    mdl = factory()
    tr = fit_rows(r, train_merchants)
    y = r.y.fillna(0).astype(int).to_numpy() if "y" in r else np.zeros(len(r), int)
    sup = getattr(mdl, "supervised", False)
    if getattr(mdl, "needs_frame", False):
        return mdl.fit(r).score(r), mdl
    feats = FEATURE_SETS[fs]
    if getattr(mdl, "is_seq", False):
        S = sequences(r, feats)
        sc = _Scaler().fit(S[tr][:, -1, :])
        S = sc(S).astype(np.float32)
        keep = tr & (y == 0)
        mdl.fit(S[keep])
        mdl.scaler = sc
        return mdl.score(S), mdl
    X = r[feats].to_numpy(float)
    sc = _Scaler().fit(X[tr & (y == 0)])
    Xs = sc(X)
    mdl.scaler = sc
    if sup:
        mdl.fit(Xs[tr], y[tr])
    else:
        mdl.fit(Xs[tr & (y == 0)])
    return np.asarray(mdl.score(Xs), float), mdl


def conformal_evidence(score: np.ndarray, ref: np.ndarray) -> np.ndarray:
    """-log10 of the conformal p-value of each score against a reference (training-normal) sample."""
    ref = np.sort(ref)
    n = len(ref)
    ge = n - np.searchsorted(ref, score, side="left")
    return -np.log10((ge + 1) / (n + 1))


def model_evidence(name, r, train_merchants=None):
    """Score + conformal evidence (reference = normal training days of training merchants)."""
    s, mdl = fit_score(name, r, train_merchants)
    tr = fit_rows(r, train_merchants)
    y = r.y.fillna(0).to_numpy() if "y" in r else np.zeros(len(r))
    return s, conformal_evidence(s, s[tr & (y == 0)]), mdl


# =================================================================== selected model: deep-ensemble consensus
def load_selection() -> dict:
    """Winners written by the benchmark notebooks (artifacts/model_selection.json); config defaults otherwise."""
    import json
    sel = dict(members=list(config.DEEP_CONSENSUS_MEMBERS), floor=config.DEEP_FLOOR,
               weight_grid=list(config.DEEP_WEIGHT_GRID), forecast_members=list(config.FORECAST_MEMBERS), source="config defaults")
    p = config.MODEL_SELECTION
    if p.exists():
        j = json.loads(p.read_text())
        a, f = j.get("anomaly", {}), j.get("forecast", {})
        sel.update(members=a.get("consensus_members", sel["members"]), floor=a.get("consensus_floor", sel["floor"]),
                   weight_grid=a.get("weight_grid", sel["weight_grid"]),
                   forecast_members=f.get("members", sel["forecast_members"]), source=str(p.name))
    return sel


def deep_consensus(r: pd.DataFrame, y: np.ndarray | None = None, train_merchants=None, members=None):
    """Median conformal evidence of the consensus members, each fitted (one-class) on the normal
    training-period days of the training merchants. `y` = labels aligned with r (NaN = unlabelled);
    only labels of `train_merchants` are ever read. Returns (consensus, {member: evidence})."""
    members = list(members or load_selection()["members"])
    yy = np.full(len(r), np.nan) if y is None else np.asarray(y, float).copy()
    if train_merchants is not None:
        yy[~r.merchant_id.isin(train_merchants).to_numpy()] = np.nan   # hidden labels are never read
    base = r.drop(columns=[c for c in ("y",) if c in r])
    d = prepare(base.assign(y=yy, _row=np.arange(len(r))))           # prepare() re-sorts: keep the row id
    rows = d._row.to_numpy()
    per = {}
    for name in members:
        _, e, _ = model_evidence(name, d, train_merchants)
        out = np.empty(len(r))
        out[rows] = e
        per[name] = out
    return np.median(np.vstack(list(per.values())), axis=0), per
