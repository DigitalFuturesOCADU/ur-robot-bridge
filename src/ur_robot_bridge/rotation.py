"""Rotation helpers for UR axis-angle vectors, using unit quaternions (w, x, y, z)."""

from __future__ import annotations

import math

from .vec import Vec3

Quat = tuple[float, float, float, float]


def quat_from_rotvec(r: Vec3) -> Quat:
    angle = math.sqrt(r[0] * r[0] + r[1] * r[1] + r[2] * r[2])
    if angle < 1e-12:
        return (1.0, 0.0, 0.0, 0.0)
    s = math.sin(angle / 2.0) / angle
    return (math.cos(angle / 2.0), r[0] * s, r[1] * s, r[2] * s)


def rotvec_from_quat(q: Quat) -> Vec3:
    w, x, y, z = _positive(_normalize(q))
    s = math.sqrt(x * x + y * y + z * z)
    if s < 1e-12:
        return (0.0, 0.0, 0.0)
    angle = 2.0 * math.atan2(s, w)
    k = angle / s
    return (x * k, y * k, z * k)


def mul(a: Quat, b: Quat) -> Quat:
    aw, ax, ay, az = a
    bw, bx, by, bz = b
    return (
        aw * bw - ax * bx - ay * by - az * bz,
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
    )


def conj(q: Quat) -> Quat:
    return (q[0], -q[1], -q[2], -q[3])


def angle_between(a: Quat, b: Quat) -> float:
    """Smallest rotation angle, in radians, that takes a to b."""
    # atan2 of the relative rotation stays accurate for tiny angles, where acos does not.
    w, x, y, z = mul(b, conj(a))
    return 2.0 * math.atan2(math.sqrt(x * x + y * y + z * z), abs(w))


def angular_velocity(prev: Quat, new: Quat, dt: float) -> Vec3:
    """Angular velocity in the base frame that turns prev into new over dt."""
    r = rotvec_from_quat(mul(new, conj(prev)))
    return (r[0] / dt, r[1] / dt, r[2] / dt)


def rotate(q: Quat, v: Vec3) -> Vec3:
    """v turned by q."""
    w, x, y, z = mul(mul(q, (0.0, v[0], v[1], v[2])), conj(q))
    return (x, y, z)


def quat_from_axis_angle(axis: Vec3, angle: float) -> Quat:
    """Turn by angle in radians about a unit axis."""
    s = math.sin(angle / 2.0)
    return (math.cos(angle / 2.0), axis[0] * s, axis[1] * s, axis[2] * s)


def slerp(a: Quat, b: Quat, t: float) -> Quat:
    """Spherical interpolation from a toward b along the shortest path."""
    dot = a[0] * b[0] + a[1] * b[1] + a[2] * b[2] + a[3] * b[3]
    if dot < 0.0:
        b = (-b[0], -b[1], -b[2], -b[3])
        dot = -dot
    if dot > 0.9999995:
        return _normalize(tuple(x + t * (y - x) for x, y in zip(a, b)))  # type: ignore[arg-type]
    theta = math.acos(dot)
    sa = math.sin((1.0 - t) * theta) / math.sin(theta)
    sb = math.sin(t * theta) / math.sin(theta)
    return _normalize(tuple(sa * x + sb * y for x, y in zip(a, b)))  # type: ignore[arg-type]


# Tool angles: turn (yaw) around the vertical, then tilt about the base x and y
# axes, both applied to a base orientation such as the config's tool pointing down.


def tool_orientation(base: Quat, yaw: float, tilt_x: float, tilt_y: float) -> Quat:
    """The base orientation turned by yaw about base z, then tilted about base y and x."""
    q = mul(quat_from_rotvec((0.0, 0.0, yaw)), base)
    q = mul(quat_from_rotvec((0.0, tilt_y, 0.0)), q)
    return _normalize(mul(quat_from_rotvec((tilt_x, 0.0, 0.0)), q))


def tool_angles(base: Quat, q: Quat) -> Vec3:
    """(yaw, tilt_x, tilt_y) in radians that tool_orientation turns base into q."""
    m = matrix(mul(q, conj(base)))  # = Rx(tilt_x) Ry(tilt_y) Rz(yaw)
    tilt_y = math.asin(max(-1.0, min(1.0, m[0][2])))
    tilt_x = math.atan2(-m[1][2], m[2][2])
    yaw = math.atan2(-m[0][1], m[0][0])
    return (yaw, tilt_x, tilt_y)


def matrix(q: Quat) -> list[list[float]]:
    w, x, y, z = _normalize(q)
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y)],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x)],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)],
    ]


def _normalize(q: Quat) -> Quat:
    n = math.sqrt(sum(x * x for x in q))
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def _positive(q: Quat) -> Quat:
    return q if q[0] >= 0.0 else (-q[0], -q[1], -q[2], -q[3])
