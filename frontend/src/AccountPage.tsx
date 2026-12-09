import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Empty,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Space,
  Tabs,
  Tag,
} from "antd";
import { business } from "./api";
import { EnrollmentForm } from "./ApplicationPage";

const statusNames: Record<string, string> = {
  uninsured: "未投保",
  applying: "部分已投保",
  insured: "已投保",
  pending_payment: "待支付",
  completed: "已完成",
  cancelled: "已取消",
  active: "生效中",
};
export function AccountPage() {
  const [tab, setTab] = useState("insurance-plans");
  const [items, setItems] = useState<any[]>([]);
  const [products, setProducts] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<any>(null);
  const [view, setView] = useState<any>(null);
  const [pay, setPay] = useState<any>(null);
  const [busy, setBusy] = useState(false);
  function load() {
    setError("");
    business(`/${tab}`)
      .then((r) => setItems(r.items))
      .catch((e) => setError(e.message));
  }
  useEffect(() => {
    load();
  }, [tab]);
  useEffect(() => {
    business("/products")
      .then(setProducts)
      .catch(() => {});
  }, []);
  async function save(values: any) {
    setBusy(true);
    try {
      await business(`/insurance-plans/${editing.id}`, {
        method: "PUT",
        body: JSON.stringify({
          ...values,
          version: editing.version,
          insured_profile: editing.insured_profile,
        }),
      });
      setEditing(null);
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function cancel(id: string) {
    try {
      await business(`/orders/${id}/cancel`, { method: "POST" });
      load();
    } catch (e) {
      setError((e as Error).message);
    }
  }
  async function detail(id: string) {
    try {
      setView(await business(`/${tab}/${id}`));
    } catch (e) {
      setError((e as Error).message);
    }
  }
  return (
    <main style={{ maxWidth: 1050, margin: "30px auto", padding: 20 }}>
      <Space>
        <a href="/">返回商城</a>
        <a href="/advisor">咨询保险顾问</a>
        <a href="/knowledge">知识库维护</a>
      </Space>
      <h1>我的保障</h1>
      <Tabs
        activeKey={tab}
        onChange={(v) => {
          setItems([]);
          setTab(v);
        }}
        items={[
          { key: "insurance-plans", label: "我的方案" },
          { key: "orders", label: "我的订单" },
          { key: "policies", label: "我的保单" },
        ]}
      />
      {error && (
        <Alert
          type="error"
          message={error}
          closable
          onClose={() => setError("")}
        />
      )}
      {!items.length && <Empty description="暂无记录" />}
      {items.map((item) => (
        <Card
          key={item.id}
          style={{ marginBottom: 18 }}
          title={item.plan_name || item.order_number || item.policy_number}
          extra={<Tag>{statusNames[item.status] || item.status}</Tag>}
        >
          {tab === "insurance-plans" ? (
            <>
              <p>{item.summary}</p>
              <p>年预算：{item.annual_premium_budget ?? "未设置"}</p>
              {item.items.map((p: any) => (
                <Card key={p.id} size="small" style={{ marginBottom: 8 }}>
                  <Space wrap>
                    <strong>{p.name}</strong>
                    <Tag>{statusNames[p.status]}</Tag>
                    <span>{p.recommendation_reason}</span>
                    {p.status !== "insured" && (
                      <Button
                        href={`/apply?product_id=${p.product_id}&plan_id=${item.id}&item_id=${p.id}`}
                      >
                        试算并模拟投保
                      </Button>
                    )}
                  </Space>
                </Card>
              ))}
              <Button
                disabled={item.status !== "uninsured"}
                onClick={() => setEditing(item)}
              >
                编辑方案
              </Button>
              {item.status !== "uninsured" && (
                <span> 包含已投保产品，保留原方案记录</span>
              )}
            </>
          ) : (
            <>
              <p>
                {tab === "orders"
                  ? `金额：¥${item.total_premium}`
                  : `${item.product_name} · 保费：¥${item.premium_amount ?? "—"}`}
              </p>
              <Space>
                <Button onClick={() => detail(item.id)}>查看详情</Button>
                {item.status === "pending_payment" && (
                  <>
                    <Button type="primary" onClick={() => setPay(item)}>
                      继续模拟支付
                    </Button>
                    <Button onClick={() => cancel(item.id)}>取消订单</Button>
                  </>
                )}
              </Space>
            </>
          )}
        </Card>
      ))}
      <Modal
        open={!!editing}
        title="修改保险方案"
        onCancel={() => setEditing(null)}
        footer={null}
        destroyOnHidden
        width={700}
      >
        {editing && (
          <Form
            layout="vertical"
            initialValues={{
              ...editing,
              items: editing.items.map((i: any) => ({
                product_id: i.product_id,
                priority: i.priority,
                recommendation_reason: i.recommendation_reason,
                annual_premium_budget: i.annual_premium_budget,
              })),
            }}
            onFinish={save}
          >
            <Form.Item
              name="plan_name"
              label="方案名称"
              rules={[{ required: true, max: 120 }]}
            >
              <Input />
            </Form.Item>
            <Form.Item name="summary" label="方案说明">
              <Input.TextArea />
            </Form.Item>
            <Form.Item name="annual_premium_budget" label="年预算">
              <InputNumber min={0} precision={2} />
            </Form.Item>
            <Form.Item name="budget_note" label="预算备注">
              <Input />
            </Form.Item>
            <Form.List name="items">
              {(fields, { add, remove }) => (
                <>
                  {fields.map((f) => (
                    <Card key={f.key} size="small" style={{ marginBottom: 12 }}>
                      <Form.Item
                        name={[f.name, "product_id"]}
                        label="产品"
                        rules={[{ required: true }]}
                      >
                        <Select
                          options={products.map((p) => ({
                            value: p.id,
                            label: p.name,
                          }))}
                        />
                      </Form.Item>
                      <Form.Item
                        name={[f.name, "priority"]}
                        label="优先级"
                        rules={[{ required: true }]}
                      >
                        <InputNumber min={1} />
                      </Form.Item>
                      <Form.Item
                        name={[f.name, "recommendation_reason"]}
                        label="推荐理由"
                      >
                        <Input />
                      </Form.Item>
                      <Form.Item
                        name={[f.name, "annual_premium_budget"]}
                        label="产品年预算"
                      >
                        <InputNumber min={0} precision={2} />
                      </Form.Item>
                      <Button
                        danger
                        disabled={fields.length === 1}
                        onClick={() => remove(f.name)}
                      >
                        移除此产品
                      </Button>
                    </Card>
                  ))}
                  <Button onClick={() => add({ priority: fields.length + 1 })}>
                    添加产品
                  </Button>
                </>
              )}
            </Form.List>
            <Button
              type="primary"
              htmlType="submit"
              loading={busy}
              style={{ marginTop: 16 }}
            >
              保存修改
            </Button>
          </Form>
        )}
      </Modal>
      <Modal
        open={!!view}
        title={tab === "policies" ? "模拟保单详情" : "订单详情"}
        onCancel={() => setView(null)}
        footer={null}
        width={650}
      >
        {view && (
          <>
            <Alert type="info" message="教学记录，不发生真实承保与扣款" />
            <p>编号：{view.policy_number || view.order_number}</p>
            <p>状态：{statusNames[view.status] || view.status}</p>
            <p>金额：¥{view.premium_amount ?? view.total_premium}</p>
            {view.policy_number ? (
              <>
                <p>投保人：{view.holder_name}</p>
                <p>
                  被保人：{view.insured_name} · {view.insured_id_no_masked}
                </p>
                <p>保障金额：{view.coverage_amount}</p>
                <p>
                  保障期间：{new Date(view.effective_at).toLocaleDateString()}{" "}
                  至 {new Date(view.expires_at).toLocaleDateString()}
                </p>
                <p>{view.policy_snapshot?.notice}</p>
              </>
            ) : (
              view.items?.map((i: any) => (
                <p key={i.quote_id}>
                  {i.name} · ¥{i.premium}
                </p>
              ))
            )}
          </>
        )}
      </Modal>
      <Modal
        open={!!pay}
        title="继续模拟投保"
        onCancel={() => setPay(null)}
        footer={null}
        destroyOnHidden
      >
        {pay && (
          <EnrollmentForm
            orderId={pay.id}
            onDone={() => {
              setPay(null);
              load();
            }}
          />
        )}
      </Modal>
    </main>
  );
}
