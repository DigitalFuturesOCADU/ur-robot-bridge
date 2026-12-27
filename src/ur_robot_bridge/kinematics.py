"""Forward kinematics for the UR10e, from its nominal DH parameters.

The motion gate uses this to check joint setpoints against the workspace box.
Real arms carry calibration corrections, so the result can differ from the
robot's own TCP pose by a few millimetres. The gate compares the two before
any joint motion and refuses if they differ by more than KINEMATICS_TOLERANCE.

Angles in radians, lengths in metres, poses as [x, y, z, rx, ry, rz] in the
base frame that ur_rtde reports.
"""

from __future__ import annotations

import math

from .rotation import Quat, conj, mul, quat_from_rotvec, rotvec_from_quat

Joints6 = tuple[float, float, float, float, float, float]
Pose6 = tuple[float, float, float, float, float, float]
Mat4 = list[list[float]]

# Universal Robots' published DH parameters for the UR10e.
UR10E_DH = {
    "d": (0.1807, 0.0, 0.0, 0.17415, 0.11985, 0.11655),
    "a": (0.0, -0.6127, -0.57155, 0.0, 0.0, 0.0),
    "alpha": (math.pi / 2, 0.0, 0.0, math.pi / 2, -math.pi / 2, 0.0),
}

# How far the model may disagree with the robot before the gate refuses
# joint motion. To check on the real arm.
KINEMATICS_TOLERANCE = 0.01


def forward(q: Joints6 | list[float], tcp: Pose6 | list[float] = (0.0,) * 6) -> Pose6:
    """TCP pose for joint positions q, with the given TCP offset from the flange."""
    m = _flange(q)
    m = _mul(m, _pose_matrix(tcp))
    position = (m[0][3], m[1][3], m[2][3])
    rotvec = rotvec_from_quat(_quat_from_matrix(m))
    return (*position, *rotvec)  # type: ignore[return-value]


def frame(q: Joints6 | list[float], tcp: Pose6 | list[float] = (0.0,) * 6) -> tuple[tuple[float, float, float], Quat]:
    """TCP position and orientation, computed once."""
    m = _mul(_flange(q), _pose_matrix(tcp))
    return (m[0][3], m[1][3], m[2][3]), _quat_from_matrix(m)


def chain(q: Joints6 | list[float], tcp: Pose6 | list[float] = (0.0,) * 6) -> list[tuple[float, float, float]]:
    """Origins of the base, each joint frame, the flange and the TCP. For drawing the arm."""
    d, a, alpha = UR10E_DH["d"], UR10E_DH["a"], UR10E_DH["alpha"]
    m = _identity()
    points = [(0.0, 0.0, 0.0)]
    for i in range(6):
        ct, st = math.cos(q[i]), math.sin(q[i])
        ca, sa = math.cos(alpha[i]), math.sin(alpha[i])
        # Split each link at its d offset, so the drawing follows the arm's real bends.
        m = _mul(m, [[ct, -st, 0.0, 0.0], [st, ct, 0.0, 0.0], [0.0, 0.0, 1.0, d[i]], [0.0, 0.0, 0.0, 1.0]])
        if d[i]:
            points.append((m[0][3], m[1][3], m[2][3]))
        m = _mul(m, [[1.0, 0.0, 0.0, a[i]], [0.0, ca, -sa, 0.0], [0.0, sa, ca, 0.0], [0.0, 0.0, 0.0, 1.0]])
        if a[i]:
            points.append((m[0][3], m[1][3], m[2][3]))
    m = _mul(m, _pose_matrix(tcp))
    points.append((m[0][3], m[1][3], m[2][3]))
    return points


def heights(q: Joints6 | list[float]) -> tuple[list[float], tuple[float, float, float]]:
    """How high the end of each link is, and how far each flange axis points up.

    The six heights are the DH frames after each joint: the shoulder, the
    elbow, the end of the forearm, wrist 1, wrist 2 and the flange. This is the
    third row of the arm's matrices, so it costs little at the servo rate.
    """
    d, a, alpha = UR10E_DH["d"], UR10E_DH["a"], UR10E_DH["alpha"]
    x, y, z, p = 0.0, 0.0, 1.0, 0.0
    out = []
    for i in range(6):
        ct, st = math.cos(q[i]), math.sin(q[i])
        ca, sa = math.cos(alpha[i]), math.sin(alpha[i])
        along, across = x * ct + y * st, y * ct - x * st
        p += along * a[i] + z * d[i]
        x, y, z = along, across * ca + z * sa, z * ca - across * sa
        out.append(p)
    return out, (x, y, z)


def position(q: Joints6 | list[float], tcp: Pose6 | list[float] = (0.0,) * 6) -> tuple[float, float, float]:
    m = _mul(_flange(q), _pose_matrix(tcp))
    return (m[0][3], m[1][3], m[2][3])


def orientation(q: Joints6 | list[float], tcp: Pose6 | list[float] = (0.0,) * 6) -> Quat:
    return _quat_from_matrix(_mul(_flange(q), _pose_matrix(tcp)))


def inverse_near(pose: Pose6, seed: Joints6, tcp: Pose6 = (0.0,) * 6, *, iterations: int = 50) -> Joints6:
    """Joint positions near `seed` that reach `pose`, by Newton steps.

    For the fake driver and tests. The real robot does its own inverse
    kinematics. Raises ValueError if it does not converge.
    """
    q = list(seed)
    goal_p = pose[:3]
    goal_q = quat_from_rotvec(tuple(pose[3:]))  # type: ignore[arg-type]
    for _ in range(iterations):
        err = _pose_error(q, tcp, goal_p, goal_q)
        if max(abs(e) for e in err) < 1e-10:
            return tuple(q)  # type: ignore[return-value]
        jac = _jacobian(q, tcp, goal_p, goal_q, err)
        step = _solve(jac, [-e for e in err])
        q = [a + b for a, b in zip(q, step)]
    raise ValueError("Inverse kinematics did not converge")


def inverse_step(pose: Pose6, seed: Joints6, tcp: Pose6 = (0.0,) * 6, *, iterations: int = 30) -> Joints6:
    """Joint positions for `pose` that are the nearest to `seed`, turn for turn.

    Newton steps can land a whole turn away on a joint, which reaches the same
    pose. Each joint is brought back to within half a turn of the seed, so the
    change from the seed is the real joint motion.
    """
    q = inverse_near(pose, seed, tcp, iterations=iterations)
    return tuple(s + math.remainder(a - s, 2 * math.pi) for a, s in zip(q, seed))  # type: ignore[return-value]


# Internals


def _flange(q) -> Mat4:
    m = _identity()
    d, a, alpha = UR10E_DH["d"], UR10E_DH["a"], UR10E_DH["alpha"]
    for i in range(6):
        ct, st = math.cos(q[i]), math.sin(q[i])
        ca, sa = math.cos(alpha[i]), math.sin(alpha[i])
        link = [
            [ct, -st * ca, st * sa, a[i] * ct],
            [st, ct * ca, -ct * sa, a[i] * st],
            [0.0, sa, ca, d[i]],
            [0.0, 0.0, 0.0, 1.0],
        ]
        m = _mul(m, link)
    return m


def _pose_matrix(pose) -> Mat4:
    w, x, y, z = quat_from_rotvec(tuple(pose[3:]))
    return [
        [1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y), pose[0]],
        [2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x), pose[1]],
        [2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y), pose[2]],
        [0.0, 0.0, 0.0, 1.0],
    ]


def _quat_from_matrix(m: Mat4) -> Quat:
    tr = m[0][0] + m[1][1] + m[2][2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = (0.25 * s, (m[2][1] - m[1][2]) / s, (m[0][2] - m[2][0]) / s, (m[1][0] - m[0][1]) / s)
    elif m[0][0] > m[1][1] and m[0][0] > m[2][2]:
        s = math.sqrt(1.0 + m[0][0] - m[1][1] - m[2][2]) * 2
        q = ((m[2][1] - m[1][2]) / s, 0.25 * s, (m[0][1] + m[1][0]) / s, (m[0][2] + m[2][0]) / s)
    elif m[1][1] > m[2][2]:
        s = math.sqrt(1.0 + m[1][1] - m[0][0] - m[2][2]) * 2
        q = ((m[0][2] - m[2][0]) / s, (m[0][1] + m[1][0]) / s, 0.25 * s, (m[1][2] + m[2][1]) / s)
    else:
        s = math.sqrt(1.0 + m[2][2] - m[0][0] - m[1][1]) * 2
        q = ((m[1][0] - m[0][1]) / s, (m[0][2] + m[2][0]) / s, (m[1][2] + m[2][1]) / s, 0.25 * s)
    n = math.sqrt(sum(c * c for c in q))
    return tuple(c / n for c in q)  # type: ignore[return-value]


def _pose_error(q, tcp, goal_p, goal_q) -> list[float]:
    m = _mul(_flange(q), _pose_matrix(tcp))
    p = (m[0][3], m[1][3], m[2][3])
    rq = _quat_from_matrix(m)
    diff = mul(rq, conj(goal_q))
    if diff[0] < 0:
        diff = tuple(-c for c in diff)
    rot = rotvec_from_quat(diff)  # type: ignore[arg-type]
    return [p[0] - goal_p[0], p[1] - goal_p[1], p[2] - goal_p[2], *rot]


def _jacobian(q, tcp, goal_p, goal_q, err) -> list[list[float]]:
    h = 1e-7
    cols = []
    for j in range(6):
        qq = list(q)
        qq[j] += h
        e2 = _pose_error(qq, tcp, goal_p, goal_q)
        cols.append([(b - a) / h for a, b in zip(err, e2)])
    return [[cols[j][i] for j in range(6)] for i in range(6)]


def _solve(a: list[list[float]], b: list[float]) -> list[float]:
    """Solve a x = b by Gaussian elimination with partial pivoting."""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-12:
            raise ValueError("Inverse kinematics hit a singular configuration")
        m[col], m[piv] = m[piv], m[col]
        for r in range(col + 1, n):
            f = m[r][col] / m[col][col]
            for c in range(col, n + 1):
                m[r][c] -= f * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
    return x


def _identity() -> Mat4:
    return [[1.0 if i == j else 0.0 for j in range(4)] for i in range(4)]


def _mul(a: Mat4, b: Mat4) -> Mat4:
    return [[sum(a[i][k] * b[k][j] for k in range(4)) for j in range(4)] for i in range(4)]
