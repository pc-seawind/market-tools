"""检验达到旧收入线需要的供货及营运资金；不是另一次订单预测。"""


def calculate(x, flow=None, perpetuity=None):
    base = x["run"] / 4
    c = base * x["cost_rate"]
    inv, ar, ap, pre = x["balance"]
    u = inv / c
    last = 1
    rows = []
    for t in range(9):
        sales = (
            (x["s0"] - x["nine"])
            if t == 0
            else (x["sales"] if t <= 4 else x["base_s"]) / 4
        )
        q = sales / base
        next_q = (x["sales"] if t < 4 else x["base_s"]) / x["run"]
        # 期末补足下一季周转；不可能采购负数，过量转到下期
        buy = max(0, q + x["balance"][0] / c * next_q - u)
        amount = buy * c
        cost = (inv + amount) * q / (u + buy)
        stock = inv + amount - cost
        recv = x["balance"][1] * q
        due = x["balance"][2] * buy
        deposit = x["balance"][3] * next_q
        cash_in = sales + ar - recv
        cash_out = amount + ap - due + deposit - pre
        fees = sales * x["expense"]
        core = sales - cost - fees
        tax = max(0, core) * x["tax"]
        reinvest = max(q - last, 0) * x["run"] * x["kf"]
        net = cash_in - cash_out - fees - tax - reinvest
        rows.append(
            dict(
                period="26Q4" if not t else f"{27 + (t - 1) // 4}Q{(t - 1) % 4 + 1}",
                sales=sales,
                required_at_90=sales / 0.9,
                relative=q,
                starts_at_90_yield=q / 0.9,
                order_next=next_q * base,
                opening=inv,
                buy=buy,
                purchase=amount,
                cost=cost,
                ending=stock,
                ar=recv,
                ap=due,
                pre=deposit,
                receipts=cash_in,
                paid=cash_out,
                fee=fees,
                core=core,
                tax=tax,
                reinvest=reinvest,
                net=net,
                delay15=net - sales * 15 / 91.25,
                days_to_zero=net * 91.25 / sales,
            )
        )
        u += buy - q
        inv, ar, ap, pre, last = stock, recv, due, deposit, q
    # delay15 保留作旧接口单季值，不可相加。
    for r, extended in zip(rows, delay_path(rows, [0] + [15] * 8), strict=True):
        r.update(extended)
    return dict(code=x["code"], rows=rows)


def delay_path(rows, days):
    """独立冲击不能累计。连续延收只扣应收存量变化，解除时释放。"""
    previous = 0
    for r, d in zip(rows, days, strict=True):
        balance = r["sales"] * d / 91.25
        yield dict(
            period=r["period"],
            sales=r["sales"],
            net=r["net"],
            isolated15_nonadditive=r["net"] - r["sales"] * 15 / 91.25,
            days=d,
            extra_ar=balance,
            delta_ar=balance - previous,
            sustained=r["net"] - balance + previous,
        )
        previous = balance
