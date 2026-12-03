# See FINDINGS 2026-12-03 "Convolutions on the unit's GPU".
"""A 3x3 stride-1 'SAME' convolution for this ROCm build: forward and input gradient use the library kernels (fast);
the weight gradient, which the library computes ~15x slower here, is nine shifted copies times one matrix multiply."""
import jax, jax.numpy as jnp

DN = ("NHWC", "HWIO", "NHWC")


def _native(a, k):
    return jax.lax.conv_general_dilated(a, k, (1, 1), "SAME", dimension_numbers=DN)


def _patches(a):
    p = jnp.pad(a, ((0, 0), (1, 1), (1, 1), (0, 0)))
    H, W = a.shape[1], a.shape[2]
    return jnp.concatenate([p[:, i:i + H, j:j + W] for i in range(3) for j in range(3)], -1)  # (kh, kw, channel)


@jax.custom_vjp
def conv3x3(a, k):
    return _native(a, k)


def _fwd(a, k):
    return _native(a, k), (a, k)


def _bwd(saved, g):
    a, k = saved
    _, input_grad = jax.vjp(lambda x: _native(x, k), a)
    patches = _patches(a)
    dk = jnp.einsum("nhwp,nhwo->po", patches, g).reshape(k.shape)
    return input_grad(g)[0], dk


conv3x3.defvjp(_fwd, _bwd)
