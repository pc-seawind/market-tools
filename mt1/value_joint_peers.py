"""只补原来无效的同行杠杆列；不重跑三法、单项、共同联合和其他列。"""

if __package__:
    from .value_joint_model import peer_cost, reprice


def calculate(x, flow, perpetuity):
    a = x["saved"]["assumptions"]
    main = x["saved"]["cases"]["基"]
    cost = peer_cost(x, a)
    return reprice(x, a, main, cost, dict(code=x["code"], **cost), perpetuity)
