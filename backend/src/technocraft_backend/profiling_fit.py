"""CPU-only DTW fitting; this module is never imported by the API or CDC writer."""

from dataclasses import dataclass

from .config import UserError
from .profiling import CONFIG, InputSnapshot, cluster_summary
from .profiling_schemas import ClusterSummary


@dataclass
class FittedSnapshot:
    clusters: list[ClusterSummary]
    members: list[dict]
    quality: dict


def fit(data: InputSnapshot):
    try:
        import numpy as np
        from tslearn.clustering import TimeSeriesKMeans, silhouette_score
        from tslearn.metrics import cdist_dtw
        from tslearn.preprocessing import TimeSeriesScalerMeanVariance
    except ImportError as exc:
        raise UserError("Install profiling dependencies: uv sync --extra profiling") from exc

    eligible = [p for p in data.profiles if p.eligibility == "eligible"]
    members = {
        p.merchant_id: {"profile": p.model_dump(mode="json"), "distance": None, "cluster_id": None}
        for p in data.profiles
    }
    quality = {"candidate_scores": {}, "silhouette_score": None}
    if len(eligible) < 4:
        return FittedSnapshot([], list(members.values()), quality)
    values = np.array([[p.transaction_count for p in m.series] for m in eligible])[:, :, None]
    values = TimeSeriesScalerMeanVariance().fit_transform(values)
    distinct = len(np.unique(np.round(values[:, :, 0], 12), axis=0))
    maximum = min(CONFIG["max_clusters"], len(eligible) // 2, distinct)
    if maximum < 2:
        return FittedSnapshot([], list(members.values()), quality)
    params = {"global_constraint": "sakoe_chiba", "sakoe_chiba_radius": 2}
    distances = cdist_dtw(values, n_jobs=1, **params)
    np.fill_diagonal(distances, 0)
    best_model, best_score = None, -float("inf")
    for k in range(CONFIG["min_clusters"], maximum + 1):
        model = TimeSeriesKMeans(
            n_clusters=k,
            metric="dtw",
            metric_params=params,
            random_state=CONFIG["random_state"],
            n_init=CONFIG["n_init"],
            max_iter=CONFIG["max_iter"],
            max_iter_barycenter=CONFIG["max_iter_barycenter"],
            n_jobs=1,
        ).fit(values)
        sizes = np.bincount(model.labels_, minlength=k)
        if min(sizes) < CONFIG["min_cluster_members"]:
            continue
        score = float(silhouette_score(distances, model.labels_, metric="precomputed"))
        if not np.isfinite(score):
            continue
        quality["candidate_scores"][str(k)] = score
        # Ascending k and a small numerical tolerance prefer fewer groups on ties.
        if score > best_score + 1e-9:
            best_model, best_score = model, score
    if best_model is None:
        return FittedSnapshot([], list(members.values()), quality)
    quality["silhouette_score"] = best_score
    center_distances = cdist_dtw(values, best_model.cluster_centers_, n_jobs=1, **params)
    labels = sorted(
        set(best_model.labels_),
        key=lambda label: tuple(
            p.merchant_id
            for p, assigned in zip(eligible, best_model.labels_, strict=True)
            if assigned == label
        ),
    )
    clusters = []
    for cluster_id, label in enumerate(labels, 1):
        indexes = [i for i, assigned in enumerate(best_model.labels_) if assigned == label]
        profiles = [eligible[i] for i in indexes]
        representative = min(
            indexes, key=lambda i: (center_distances[i, label], eligible[i].merchant_id)
        )
        clusters.append(
            cluster_summary(
                cluster_id,
                best_model.cluster_centers_[label, :, 0].tolist(),
                profiles,
                eligible[representative].merchant_id,
            )
        )
        for i in indexes:
            members[eligible[i].merchant_id].update(
                cluster_id=cluster_id, distance=float(center_distances[i, label])
            )
    return FittedSnapshot(clusters, list(members.values()), quality)
