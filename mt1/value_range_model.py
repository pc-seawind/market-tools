"""用发行人身份运行旧模型；断点以独立情景ID登记。"""

if __package__:
    from .value_joint_model import calculate as joint_model
else:
    joint_model = calculate  # noqa: F821


def calculate(x, flow, perpetuity):
    result = joint_model(x["issuer"], flow, perpetuity)
    return dict(result, issuer=result["code"], code=x["code"])
