import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Checkbox,
  Form,
  Input,
  InputNumber,
  Select,
  Space,
  Steps,
} from "antd";
import { business } from "./api";
import type { AuthSession } from "./types";

export function EnrollmentForm({
  orderId,
  onDone,
}: {
  orderId: string;
  onDone: () => void;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function pay(values: any) {
    setBusy(true);
    setError("");
    try {
      await business(`/orders/${orderId}/pay`, {
        method: "POST",
        body: JSON.stringify(values),
      });
      onDone();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Form layout="vertical" onFinish={pay}>
      <Alert
        type="warning"
        showIcon
        message="教学模拟投保，不会扣款，生成的保单不具有保险效力"
      />
      {error && <Alert type="error" message={error} />}
      <Form.Item
        name="holder_name"
        label="投保人姓名"
        rules={[{ required: true, min: 2 }]}
      >
        <Input />
      </Form.Item>
      <Form.Item
        name="insured_name"
        label="被保人姓名"
        rules={[{ required: true, min: 2 }]}
      >
        <Input />
      </Form.Item>
      <Form.Item
        name="insured_id_no"
        label="被保人证件号（可使用18位演示数据，仅保存脱敏结果）"
        rules={[{ required: true, pattern: /^\d{17}[\dXx]$/ }]}
      >
        <Input maxLength={18} />
      </Form.Item>
      <Form.Item
        name="insured_phone"
        label="联系手机"
        rules={[{ required: true, pattern: /^1\d{10}$/ }]}
      >
        <Input maxLength={11} />
      </Form.Item>
      <Form.Item
        name="accepted_notice"
        valuePropName="checked"
        rules={[
          {
            validator: (_, v) =>
              v
                ? Promise.resolve()
                : Promise.reject(new Error("请确认演示说明")),
          },
        ]}
      >
        <Checkbox>已了解本流程仅为教学模拟，不产生真实保障。</Checkbox>
      </Form.Item>
      <Form.Item
        name="accepted_health"
        valuePropName="checked"
        rules={[
          {
            validator: (_, v) =>
              v
                ? Promise.resolve()
                : Promise.reject(new Error("请确认健康告知说明")),
          },
        ]}
      >
        <Checkbox>
          已了解真实投保需要按保险公司要求完成健康告知和核保。
        </Checkbox>
      </Form.Item>
      <Button htmlType="submit" type="primary" loading={busy}>
        确认模拟支付并生成保单
      </Button>
    </Form>
  );
}

export function ApplicationPage({
  onBack,
}: {
  session: AuthSession;
  onBack: () => void;
  onSessionExpired: () => void;
}) {
  const params = new URLSearchParams(location.search);
  const pid = params.get("product_id");
  const [product, setProduct] = useState<any>(null);
  const [schema, setSchema] = useState<any>(null);
  const [quote, setQuote] = useState<any>(null);
  const [order, setOrder] = useState<any>(null);
  const [done, setDone] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [key] = useState(() =>
    Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
      b.toString(16).padStart(2, "0"),
    ).join(""),
  );
  useEffect(() => {
    Promise.all([
      business(`/products/${pid}`),
      business(`/products/${pid}/pricing-schema`),
    ])
      .then(([p, s]) => {
        setProduct(p);
        setSchema(s.schema);
      })
      .catch((e) => setError(e.message));
  }, [pid]);
  async function calculate(answers: any) {
    setBusy(true);
    setError("");
    try {
      setQuote(
        await business("/premium/quote", {
          method: "POST",
          body: JSON.stringify({ product_id: Number(pid), answers }),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function create() {
    setBusy(true);
    setError("");
    try {
      setOrder(
        await business("/orders", {
          method: "POST",
          body: JSON.stringify({
            quote_ids: [quote.quote_id],
            idempotency_key: key,
            plan_id: params.get("plan_id") || null,
            item_id: params.get("item_id") || null,
          }),
        }),
      );
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main style={{ maxWidth: 900, margin: "30px auto", padding: 20 }}>
      <Space>
        <Button onClick={onBack}>返回</Button>
        <a href="/account">我的方案 / 订单 / 保单</a>
      </Space>
      <h1>{product?.name || "产品试算与模拟投保"}</h1>
      {product && (
        <p>
          {product.insurer} · {product.description}
        </p>
      )}
      <Steps
        current={done ? 3 : order ? 2 : quote ? 1 : 0}
        items={[
          { title: "填写试算条件" },
          { title: "确认报价" },
          { title: "模拟投保" },
        ]}
        style={{ marginBottom: 24 }}
      />
      {error && <Alert type="error" message={error} />}
      {done ? (
        <Alert type="success" message="模拟保单已生成，可前往“我的保单”查看" />
      ) : order ? (
        <Card title={`订单 ${order.order_number} · ¥${order.total_premium}`}>
          <EnrollmentForm orderId={order.id} onDone={() => setDone(true)} />
        </Card>
      ) : quote ? (
        <Card title={`演示年保费 ¥${quote.annual_premium}`}>
          <Alert type="warning" message={quote.warnings.join("；")} />
          <p>报价有效期至 {new Date(quote.expires_at).toLocaleString()}</p>
          <Space>
            <Button onClick={() => setQuote(null)}>重新试算</Button>
            <Button type="primary" loading={busy} onClick={create}>
              创建订单并填写投保信息
            </Button>
          </Space>
        </Card>
      ) : schema ? (
        <Card title={schema.title}>
          <Form layout="vertical" onFinish={calculate}>
            <Alert
              type="info"
              message="试算模板与费率仅用于演示，不代表保险公司的实际承保条件和价格。"
            />
            {schema.fields.map((f: any) => {
              const options = f.options || schema[f.options_ref];
              return (
                <Form.Item
                  key={f.key}
                  name={f.key}
                  label={f.label}
                  rules={[
                    { required: f.required, message: "请填写" + f.label },
                  ]}
                >
                  {options ? (
                    <Select
                      options={options.map((o: any) =>
                        typeof o === "object"
                          ? o
                          : { value: o, label: String(o) },
                      )}
                    />
                  ) : (
                    <InputNumber
                      min={f.min ?? 0}
                      max={f.max ?? 100000000}
                      precision={f.type === "integer" ? 0 : 2}
                      style={{ width: "100%" }}
                    />
                  )}
                </Form.Item>
              );
            })}
            <Button type="primary" htmlType="submit" loading={busy}>
              计算演示保费
            </Button>
          </Form>
        </Card>
      ) : null}
    </main>
  );
}
