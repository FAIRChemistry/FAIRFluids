"""Gaussian-process surface for a property over mixture composition and temperature.

A model for "what is the viscosity of this mixture at this composition and
temperature?", built from every measured point of a system and its
sub-systems (pure components and binaries count: they are the edges and
corners of the composition simplex).

Model, for one property ``y`` (positive, e.g. viscosity) of ``c`` components::

    z = ln y                                   (log=True; viscosities span decades)
    z(x, T) = Σ_i x_i (A_i + B_i·τ)  +  f(x, τ)  +  ε,     τ = 1000 K / T

* The first term is ideal logarithmic mixing with an Arrhenius law per
  component. Its coefficients are not fitted by hand: they get a broad
  Gaussian prior and are integrated out, which is the same as adding
  ``b²·φ(x,τ)·φ(x',τ')`` to the kernel (Rasmussen & Williams 2006, §2.7). So a
  corner without data, such as a pure salt that is solid at the temperature,
  inherits honest extrapolation uncertainty instead of a confident line.
* ``f`` is a zero-mean GP with an ARD squared-exponential kernel over the mole
  fractions and τ: the non-ideal part (excess log-viscosity).
* ``ε`` is the point's own standard uncertainty (``u/y`` in log space) plus
  one fitted extra noise term, which absorbs scatter between laboratories.

Hyper-parameters (amplitude, length scales, extra noise) maximise the
marginal likelihood. Everything is plain numpy/scipy: a few hundred points need
nothing heavier.

The model never decides whether a composition exists. ``surface`` reports
the posterior standard deviation and the distance to the nearest measured
composition, and the caller (a plot, an LLM tool) greys out what is not
supported by data.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np
import pandas as pd
from scipy import linalg, optimize

#: Prior standard deviation of the ideal-mixing coefficients A_i, B_i (log units).
BASIS_PRIOR_SD = 10.0
#: Added to the kernel diagonal for a stable Cholesky factorisation.
JITTER = 1e-8
_Z95 = 1.959963984540054


def _tau(temperature_k: np.ndarray) -> np.ndarray:
    return 1000.0 / np.asarray(temperature_k, dtype=float)


def _basis(x: np.ndarray, tau: np.ndarray) -> np.ndarray:
    """Ideal log-mixing basis: columns ``x_i`` and ``x_i·τ``."""

    return np.hstack([x, x * tau[:, None]])


def _fit_subset(x: np.ndarray, max_points: Optional[int], seed: int) -> Optional[np.ndarray]:
    """Indices for the hyper-parameter fit: round-robin over distinct compositions.

    Shuffle, rank every point within its composition (rounded to 1e-3), and
    take points in rank order: first one point of every composition, then a
    second, and so on. A composition measured hundreds of times (a pure
    solvent) cannot crowd out the mixtures. ``None`` means "use all".
    """

    if max_points is None or len(x) <= max_points:
        return None
    rng = np.random.default_rng(seed)
    order = rng.permutation(len(x))
    keys = [tuple(np.round(row, 3)) for row in x[order]]
    seen: dict[tuple, int] = {}
    rank = np.empty(len(x), dtype=int)
    for i, key in enumerate(keys):
        rank[i] = seen.get(key, 0)
        seen[key] = rank[i] + 1
    chosen = order[np.argsort(rank, kind="stable")[:max_points]]
    return np.sort(chosen)


def _sq_dist(a: np.ndarray, b: np.ndarray, lengthscales: np.ndarray) -> np.ndarray:
    a = a / lengthscales
    b = b / lengthscales
    d = (a * a).sum(1)[:, None] + (b * b).sum(1)[None, :] - 2.0 * a @ b.T
    return np.maximum(d, 0.0)


@dataclass
class MixtureGP:
    """A fitted surface; build it with :meth:`fit` or :meth:`from_frame`."""

    components: list[str]
    x: np.ndarray                 # (n, c) mole fractions
    temperature: np.ndarray       # (n,) K
    z: np.ndarray                 # (n,) target (ln y when log)
    noise_var: np.ndarray         # (n,) per-point variance of z
    log: bool
    amplitude: float
    lengthscales: np.ndarray      # (c + 1,) composition..., τ
    extra_noise: float
    groups: Optional[np.ndarray] = None
    nlml: float = float("nan")        # on the points the hyper-parameters were fitted to
    fit_points: int = 0
    fit_seconds: float = float("nan")
    _chol: Optional[tuple] = field(default=None, repr=False)
    _alpha: Optional[np.ndarray] = field(default=None, repr=False)

    # ------------------------------------------------------------------ build

    @classmethod
    def fit(
        cls,
        x: np.ndarray,
        temperature_k: np.ndarray,
        y: np.ndarray,
        u: Optional[np.ndarray] = None,
        *,
        components: Optional[Sequence[str]] = None,
        log: bool = True,
        groups: Optional[Sequence[str]] = None,
        restarts: int = 3,
        seed: int = 0,
        max_fit_points: Optional[int] = 1000,
        init: Optional["MixtureGP | dict"] = None,
    ) -> "MixtureGP":
        """Fit hyper-parameters, then condition on *all* points.

        *max_fit_points*: the hyper-parameters (a handful of numbers) are
        estimated on at most this many points, chosen round-robin over the
        distinct compositions so that a corner measured 700 times (pure water)
        does not drown the mixtures. The posterior then uses every point, which
        costs a single factorisation. ``None`` fits on everything.

        *init*: hyper-parameters to start from (a fitted model or the
        ``hyperparameters`` dict of one), e.g. the previous fit of the same
        system. With *init*, one start is made unless *restarts* says more.
        """
        x = np.atleast_2d(np.asarray(x, dtype=float))
        temperature_k = np.asarray(temperature_k, dtype=float)
        y = np.asarray(y, dtype=float)
        if not (len(x) == len(temperature_k) == len(y)):
            raise ValueError("x, temperature and y must have the same length")
        if len(y) < 3:
            raise ValueError("need at least three points")
        if log and np.any(y <= 0):
            raise ValueError("log=True needs a positive property")
        if np.any(np.abs(x.sum(1) - 1.0) > 0.05):
            raise ValueError("every row of x must be a composition (Σx = 1)")
        z = np.log(y) if log else y.copy()
        if u is None:
            var = np.zeros_like(z)
        else:
            u = np.nan_to_num(np.asarray(u, dtype=float), nan=0.0)
            var = (u / y) ** 2 if log else u**2
        names = list(components) if components else [f"x{i}" for i in range(x.shape[1])]

        model = cls(
            components=names, x=x, temperature=temperature_k, z=z, noise_var=var,
            log=log, amplitude=1.0, lengthscales=np.ones(x.shape[1] + 1),
            extra_noise=0.05, groups=None if groups is None else np.asarray(groups),
        )
        started = time.perf_counter()
        fit_idx = _fit_subset(x, max_fit_points, seed)
        if isinstance(init, MixtureGP):
            init = init.hyperparameters
        model._optimise(
            restarts=restarts if init is None else max(restarts - 2, 1),
            seed=seed, idx=fit_idx, init=init,
        )
        model.fit_points = len(x) if fit_idx is None else len(fit_idx)
        model._condition()
        model.fit_seconds = time.perf_counter() - started
        return model

    @classmethod
    def from_frame(
        cls,
        frame: pd.DataFrame,
        components: Sequence[str],
        property_column: str,
        *,
        uncertainty_column: Optional[str] = None,
        temperature_column: str = "temperature [K]",
        group_column: Optional[str] = "doi",
        **kwargs,
    ) -> "MixtureGP":
        """Fit from a tidy frame such as ``GraphQuery.mixture_table``."""

        frame = frame.dropna(subset=[*components, property_column, temperature_column])
        u = None
        if uncertainty_column and uncertainty_column in frame:
            u = frame[uncertainty_column].to_numpy(dtype=float)
        groups = None
        if group_column and group_column in frame:
            groups = frame[group_column].fillna("unknown").astype(str).to_numpy()
        return cls.fit(
            frame[list(components)].to_numpy(dtype=float),
            frame[temperature_column].to_numpy(dtype=float),
            frame[property_column].to_numpy(dtype=float),
            u,
            components=components,
            groups=groups,
            **kwargs,
        )

    # ----------------------------------------------------------------- kernel

    def _features(self, x: np.ndarray, temperature_k: np.ndarray) -> np.ndarray:
        return np.hstack([x, _tau(temperature_k)[:, None]])

    def _kernel(self, xa, ta, xb, tb, amplitude=None, lengthscales=None) -> np.ndarray:
        amplitude = self.amplitude if amplitude is None else amplitude
        lengthscales = self.lengthscales if lengthscales is None else lengthscales
        fa, fb = self._features(xa, ta), self._features(xb, tb)
        k = amplitude**2 * np.exp(-0.5 * _sq_dist(fa, fb, lengthscales))
        pa, pb = _basis(xa, _tau(ta)), _basis(xb, _tau(tb))
        return k + BASIS_PRIOR_SD**2 * pa @ pb.T

    def _train_cov(self, amplitude, lengthscales, extra_noise, idx=None) -> np.ndarray:
        x, t, var = self.x, self.temperature, self.noise_var
        if idx is not None:
            x, t, var = x[idx], t[idx], var[idx]
        k = self._kernel(x, t, x, t, amplitude, lengthscales)
        k[np.diag_indices_from(k)] += var + extra_noise**2 + JITTER
        return k

    def _unpack(self, theta: np.ndarray):
        return np.exp(theta[0]), np.exp(theta[1:-1]), np.exp(theta[-1])

    @property
    def hyperparameters(self) -> dict[str, object]:
        """What :meth:`fit` accepts as ``init`` (a warm start)."""

        return {
            "amplitude": float(self.amplitude),
            "lengthscales": [float(v) for v in self.lengthscales],
            "extra_noise": float(self.extra_noise),
        }

    def _objective(self, idx: Optional[np.ndarray]):
        """Negative log marginal likelihood and its exact gradient in log θ.

        Everything that does not depend on θ (squared differences per input
        dimension, the basis term, the noise) is computed once.
        """

        x, t, z, var = self.x, self.temperature, self.z, self.noise_var
        if idx is not None:
            x, t, z, var = x[idx], t[idx], z[idx], var[idx]
        f = self._features(x, t)
        diff2 = (f[:, None, :] - f[None, :, :]) ** 2          # (m, m, d)
        basis = _basis(x, _tau(t))
        fixed = BASIS_PRIOR_SD**2 * basis @ basis.T
        fixed[np.diag_indices_from(fixed)] += var + JITTER
        n = len(z)
        const = 0.5 * n * np.log(2 * np.pi)

        def value_and_grad(theta: np.ndarray) -> tuple[float, np.ndarray]:
            amplitude, lengthscales, extra = self._unpack(theta)
            scaled = diff2 / lengthscales**2                     # (m, m, d)
            k_se = amplitude**2 * np.exp(-0.5 * scaled.sum(-1))
            k = k_se + fixed
            k[np.diag_indices_from(k)] += extra**2
            try:
                chol = linalg.cho_factor(k, lower=True, check_finite=False)
            except linalg.LinAlgError:
                return 1e25, np.zeros_like(theta)
            alpha = linalg.cho_solve(chol, z, check_finite=False)
            value = 0.5 * z @ alpha + np.log(np.diag(chol[0])).sum() + const
            # ∂/∂θ = ½ tr((K⁻¹ − ααᵀ) ∂K/∂θ)
            w = linalg.cho_solve(chol, np.eye(n), check_finite=False) - np.outer(alpha, alpha)
            wk = w * k_se
            grad = np.empty_like(theta)
            grad[0] = wk.sum()                                   # ∂K/∂log a = 2 K_se
            grad[1:-1] = 0.5 * np.einsum("ij,ijd->d", wk, scaled)  # K_se ∘ D_d/ℓ_d²
            grad[-1] = np.trace(w) * extra**2                    # ∂K/∂log s = 2 s² I
            return float(value), grad

        return value_and_grad

    def _optimise(
        self, *, restarts: int, seed: int,
        idx: Optional[np.ndarray] = None, init: Optional[dict] = None,
    ) -> None:
        c = self.x.shape[1]
        # composition length scales live on [0, 1]; τ spans roughly 2.5–3.7.
        # The amplitude is the excess over ideal mixing, in the model's units
        # (ln for a log model): above ~3 (a factor 20) it only buys wild
        # extrapolation in corners without data, never a better fit.
        bounds = (
            [(np.log(1e-3), np.log(3.0))]
            + [(np.log(0.03), np.log(10.0))] * c
            + [(np.log(0.05), np.log(50.0))]
            + [(np.log(1e-4), np.log(2.0))]
        )
        lo = np.array([b[0] for b in bounds])
        hi = np.array([b[1] for b in bounds])
        rng = np.random.default_rng(seed)
        if init is not None:
            first = np.log(np.array(
                [init["amplitude"], *init["lengthscales"], init["extra_noise"]], dtype=float
            ))
        else:
            first = np.array([np.log(0.5)] + [np.log(0.3)] * c + [np.log(1.0), np.log(0.05)])
        starts = [np.clip(first, lo, hi)]
        for _ in range(max(restarts - 1, 0)):
            starts.append(rng.uniform(lo, hi))
        objective = self._objective(idx)
        best = None
        for start in starts:
            result = optimize.minimize(objective, start, jac=True, method="L-BFGS-B",
                                       bounds=bounds)
            if best is None or result.fun < best.fun:
                best = result
        self.amplitude, self.lengthscales, self.extra_noise = self._unpack(best.x)
        self.nlml = float(best.fun)

    def _condition(self) -> None:
        k = self._train_cov(self.amplitude, self.lengthscales, self.extra_noise)
        self._chol = linalg.cho_factor(k, lower=True, check_finite=False)
        self._alpha = linalg.cho_solve(self._chol, self.z, check_finite=False)

    # ---------------------------------------------------------------- predict

    def predict(
        self, x: np.ndarray, temperature_k: np.ndarray | float
    ) -> tuple[np.ndarray, np.ndarray]:
        """Posterior mean and standard deviation of the latent ``z`` (no noise)."""

        x = np.atleast_2d(np.asarray(x, dtype=float))
        t = np.broadcast_to(np.asarray(temperature_k, dtype=float), (len(x),))
        return self._posterior(x, t, self._chol, self._alpha, None)

    def _posterior(self, x, t, chol, alpha, idx):
        xt, tt = self.x, self.temperature
        if idx is not None:
            xt, tt = xt[idx], tt[idx]
        ks = self._kernel(x, t, xt, tt)
        mean = ks @ alpha
        v = linalg.solve_triangular(chol[0], ks.T, lower=True, check_finite=False)
        prior = self.amplitude**2 + BASIS_PRIOR_SD**2 * (_basis(x, _tau(t)) ** 2).sum(1)
        var = np.maximum(prior - (v * v).sum(0), 0.0)
        return mean, np.sqrt(var)

    def nearest_composition_distance(self, x: np.ndarray) -> np.ndarray:
        """Euclidean distance (mole-fraction space) to the closest measured composition."""

        x = np.atleast_2d(np.asarray(x, dtype=float))
        known = np.unique(np.round(self.x, 4), axis=0)
        d = np.sqrt(((x[:, None, :] - known[None, :, :]) ** 2).sum(-1))
        return d.min(1)

    def to_property(self, mean: np.ndarray, sd: np.ndarray) -> dict[str, np.ndarray]:
        """Median and 95 % band of the property itself."""

        if self.log:
            return {
                "median": np.exp(mean),
                "lo95": np.exp(mean - _Z95 * sd),
                "hi95": np.exp(mean + _Z95 * sd),
            }
        return {"median": mean, "lo95": mean - _Z95 * sd, "hi95": mean + _Z95 * sd}

    def surface(self, temperature_k: float, resolution: int = 50) -> pd.DataFrame:
        """The model on a regular grid over the composition simplex at one T."""

        x = simplex_grid(len(self.components), resolution)
        mean, sd = self.predict(x, temperature_k)
        frame = pd.DataFrame(x, columns=self.components)
        frame["temperature [K]"] = float(temperature_k)
        frame["mean"] = mean
        frame["sd"] = sd
        for key, values in self.to_property(mean, sd).items():
            frame[key] = values
        frame["distance_to_data"] = self.nearest_composition_distance(x)
        return frame

    def at(self, composition: Sequence[float], temperature_k: float) -> dict[str, float]:
        """One prediction, with the numbers a caller (or an LLM tool) should report."""

        x = np.asarray(composition, dtype=float)[None, :]
        if abs(x.sum() - 1.0) > 1e-6:
            raise ValueError("composition must sum to 1")
        mean, sd = self.predict(x, temperature_k)
        out = {k: float(v[0]) for k, v in self.to_property(mean, sd).items()}
        out.update(mean=float(mean[0]), sd=float(sd[0]),
                   distance_to_data=float(self.nearest_composition_distance(x)[0]))
        return out

    # --------------------------------------------------------------- validate

    def cross_validate(self) -> pd.DataFrame:
        """Leave one group (source) out, hyper-parameters fixed.

        Per held-out source: points, RMSE and bias of ``z`` (in ln units when
        log, so 0.1 ≈ 10 %), and the share of points inside the 95 % predictive
        band (latent sd plus the point's own noise). A source far outside its
        band disagrees with the rest of the data, or sits where nothing else
        was measured.
        """

        if self.groups is None:
            raise ValueError("fit with groups= (e.g. the DOI) to cross-validate")
        # With the hyper-parameters fixed, leaving a block I out needs no
        # refit: with A = K⁻¹ and α = K⁻¹z, the held-out residual is
        # (A_II)⁻¹ α_I and its predictive covariance (noise included) is
        # (A_II)⁻¹ — the block form of Rasmussen & Williams (2006), §5.4.2.
        # One inverse for all groups instead of one factorisation per group.
        inverse = linalg.cho_solve(self._chol, np.eye(len(self.z)), check_finite=False)
        rows = []
        for group in pd.unique(self.groups):
            test = self.groups == group
            train = ~test
            if train.sum() < 3:
                continue
            block = np.linalg.inv(inverse[np.ix_(test, test)])
            resid = block @ self._alpha[test]
            pred_sd = np.sqrt(np.clip(np.diag(block), 0.0, None))
            rows.append({
                "group": group,
                "n": int(test.sum()),
                "rmse": float(np.sqrt(np.mean(resid**2))),
                "bias": float(np.mean(resid)),
                "coverage95": float(np.mean(np.abs(resid) <= _Z95 * pred_sd)),
                "distance_to_rest": float(np.max(
                    _distance(self.x[test], self.x[train])
                )),
            })
        return pd.DataFrame(rows).sort_values("rmse", ascending=False, ignore_index=True)

    def summary(self) -> dict[str, object]:
        return {
            "points": len(self.z),
            "fit_points": self.fit_points,
            "fit_seconds": round(self.fit_seconds, 2),
            "components": self.components,
            "amplitude": round(float(self.amplitude), 4),
            "lengthscales": {k: round(float(v), 4) for k, v in zip(
                [*self.components, "1000/T"], self.lengthscales, strict=True)},
            "extra_noise": round(float(self.extra_noise), 4),
            "log": self.log,
        }


def _distance(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    known = np.unique(np.round(b, 4), axis=0)
    return np.sqrt(((a[:, None, :] - known[None, :, :]) ** 2).sum(-1)).min(1)


def simplex_grid(components: int, resolution: int) -> np.ndarray:
    """All compositions with fractions in steps of ``1/resolution``."""

    if components == 1:
        return np.ones((1, 1))
    if components == 2:
        a = np.linspace(0.0, 1.0, resolution + 1)
        return np.column_stack([a, 1.0 - a])
    if components == 3:
        rows = [
            (i / resolution, j / resolution, (resolution - i - j) / resolution)
            for i in range(resolution + 1)
            for j in range(resolution + 1 - i)
        ]
        return np.asarray(rows)
    raise ValueError("surface grids are implemented for up to three components")


__all__ = ["MixtureGP", "simplex_grid"]
