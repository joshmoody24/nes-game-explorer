"""How sharp do lineage button odds get? Entropy and top-action share of saves' inherited styles."""
import sys
import numpy as np
import checkpoints
from explorers import style_values


def main():
    data = checkpoints.load(f"runs/{sys.argv[1]}/checkpoint.pkl.z", raw_states=False)
    styles = [s for s in data.get("styles") or [] if s is not None]
    rng = np.random.default_rng(0)
    pick = rng.choice(len(styles), min(20000, len(styles)), replace=False)
    entropy, top, chosen = [], [], np.array(data.get("times_chosen", []))
    for k in pick:
        v = style_values(styles[k]).astype(float)[:40]
        p = np.exp(v - v.max()); p /= p.sum()
        entropy.append(-(p * np.log2(p)).sum()); top.append(p.max())
    entropy, top = np.array(entropy), np.array(top)
    print(f"{sys.argv[1]}: {len(styles)} styles; entropy bits (uniform over 40 = {np.log2(40):.2f}): "
          f"median {np.median(entropy):.2f}, 10% {np.quantile(entropy, 0.1):.2f}, 1% {np.quantile(entropy, 0.01):.2f}; "
          f"top action share median {np.median(top):.3f}, 99% {np.quantile(top, 0.99):.3f}")


if __name__ == "__main__":
    main()
