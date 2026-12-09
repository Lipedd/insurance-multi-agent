import { useEffect, useState } from "react";
import {
  Alert,
  Button,
  Card,
  Popconfirm,
  Space,
  Table,
  Tag,
  Upload,
} from "antd";
import { business, authFetch } from "./api";
export function KnowledgePage() {
  const [data, setData] = useState<any>({ products: [], jobs: [] });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  function load() {
    business("/knowledge")
      .then(setData)
      .catch((e) => setError(e.message));
  }
  useEffect(() => {
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, []);
  async function action(path: string, method = "POST") {
    setBusy(true);
    setError("");
    try {
      const result = await business(path, { method });
      setNotice(
        result.message ||
          `已提交任务${result.queued ? "：" + result.queued.length + " 个" : ""}，可以在下方查看进度`,
      );
      load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main style={{ maxWidth: 1200, margin: "30px auto", padding: 20 }}>
      <a href="/account">返回我的保障</a>
      <h1>知识库维护</h1>
      <Alert
        type="info"
        message="仅管理员可操作。扫描会同步新增、修改和已删除的条款文件；解析与向量化可能调用付费模型。未变更文件会跳过。"
      />
      {error && <Alert type="error" message={error} />}
      {notice && <Alert type="success" message={notice} />}
      <Space style={{ margin: "18px 0" }}>
        <Popconfirm
          title="扫描文件并提交变更同步任务？"
          onConfirm={() => action("/knowledge/scan")}
        >
          <Button type="primary" loading={busy}>
            扫描并同步
          </Button>
        </Popconfirm>
        <Button onClick={load}>刷新状态</Button>
      </Space>
      <Table
        rowKey="id"
        dataSource={data.products}
        scroll={{ x: 900 }}
        columns={[
          { title: "产品", dataIndex: "name" },
          { title: "条款 PDF", dataIndex: "clause_name" },
          { title: "父块数", dataIndex: "parents" },
          {
            title: "文件状态",
            render: (_, r: any) => (
              <Tag>
                {!r.file_exists
                  ? "文件缺失"
                  : r.changed
                    ? "待同步 / 未登记"
                    : "已同步"}
              </Tag>
            ),
          },
          {
            title: "操作",
            render: (_, r: any) => (
              <Space wrap>
                <Upload
                  accept=".pdf"
                  showUploadList={false}
                  beforeUpload={async (file) => {
                    setError("");
                    try {
                      const response = await authFetch(
                        `/api/v1/knowledge/${r.id}/document`,
                        {
                          method: "PUT",
                          headers: { "Content-Type": "application/pdf" },
                          body: file,
                        },
                      );
                      const result = await response.json();
                      if (!response.ok) throw new Error(result.message);
                      setNotice("PDF 已上传，旧文件已归档，正在排队解析");
                      load();
                    } catch (e) {
                      setError((e as Error).message);
                    }
                    return false;
                  }}
                >
                  <Button>上传新版</Button>
                </Upload>
                <Button
                  disabled={!r.file_exists || busy}
                  onClick={() => action(`/knowledge/${r.id}/rebuild`)}
                >
                  重建
                </Button>
                <Popconfirm
                  title="移除此产品的检索数据？原 PDF 会保留，可以重建恢复。"
                  onConfirm={() => action(`/knowledge/${r.id}`, "DELETE")}
                >
                  <Button danger disabled={busy}>
                    移出索引
                  </Button>
                </Popconfirm>
              </Space>
            ),
          },
        ]}
      />
      <Card title="最近任务">
        <Table
          rowKey="id"
          dataSource={data.jobs}
          columns={[
            { title: "产品 ID", dataIndex: "product_id" },
            { title: "任务", dataIndex: "action" },
            { title: "状态", dataIndex: "status" },
            { title: "说明", dataIndex: "error" },
            {
              title: "更新时间",
              render: (_, r: any) => new Date(r.updated_at).toLocaleString(),
            },
          ]}
        />
      </Card>
    </main>
  );
}
