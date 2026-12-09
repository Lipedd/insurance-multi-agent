import { useState } from "react";
import { Alert, Button, Form, Input, Modal, Segmented } from "antd";
import { normalizeSession } from "./auth";
import type { AuthSession } from "./types";
export function AuthModal({
  open,
  onCancel,
  onSuccess,
}: {
  open: boolean;
  onCancel: () => void;
  onSuccess: (s: AuthSession) => void;
}) {
  const [mode, setMode] = useState("登录");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(values: Record<string, string>) {
    setBusy(true);
    setError("");
    try {
      const r = await fetch(
        "/api/v1/auth/" + (mode === "登录" ? "login" : "register"),
        {
          method: "POST",
          credentials: "include",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(values),
        },
      );
      const data = await r.json();
      if (!r.ok)
        throw new Error(data.message || "请检查填写的账号、邮箱及密码");
      onSuccess(normalizeSession(data));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal
      open={open}
      title="欢迎来到安心保"
      footer={null}
      onCancel={onCancel}
      destroyOnHidden
      centered
    >
      <Segmented
        options={["登录", "注册"]}
        value={mode}
        onChange={(v) => {
          setMode(v);
          setError("");
        }}
      />
      {error && (
        <Alert type="error" message={error} style={{ marginTop: 16 }} />
      )}
      <Form
        key={mode}
        layout="vertical"
        onFinish={submit}
        style={{ marginTop: 20 }}
      >
        <Form.Item
          label={mode === "登录" ? "用户名 / 邮箱" : "用户名"}
          name="username"
          rules={[{ required: true, min: 2 }]}
        >
          <Input autoComplete="username" />
        </Form.Item>
        {mode === "注册" && (
          <Form.Item
            label="邮箱"
            name="email"
            rules={[{ required: true, type: "email" }]}
          >
            <Input autoComplete="email" />
          </Form.Item>
        )}
        <Form.Item
          label="密码"
          name="password"
          rules={[{ required: true, min: 6 }]}
        >
          <Input.Password
            autoComplete={mode === "登录" ? "current-password" : "new-password"}
          />
        </Form.Item>
        <Button type="primary" htmlType="submit" block loading={busy}>
          {mode}
        </Button>
      </Form>
    </Modal>
  );
}
