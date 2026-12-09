"""不访问模型或数据库，验证父子关系、产品隔离和引用事件。"""
import json
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

from langchain_core.documents import Document

from app.agents.tools import query_product_clause
from app.rag.pipeline import RAGPipeline
from app.rag.retriever import ParentChunkRetriever
from app.rag.vector_store import InsuranceVectorStore


class ChunkTests(unittest.TestCase):
    def test_optimizer_cannot_replace_clause_with_lossy_summary(self):
        with TemporaryDirectory() as folder:
            data = Path(folder)
            pdf = data / "raw/kb/测试.pdf"
            pdf.parent.mkdir(parents=True)
            pdf.write_bytes(b"unit-test-pdf-placeholder")
            cache = data / "parsed" / hashlib.sha256(pdf.read_bytes()).hexdigest()
            cache.mkdir(parents=True)
            original = "# 保险条款\n## 等待期\n等待期180天。意外伤害不受等待期限制。"
            (cache / "raw.md").write_text(original, encoding="utf-8")
            pipeline = RAGPipeline(None, data_dir=data)
            pipeline._model = SimpleNamespace(invoke=MagicMock(return_value=SimpleNamespace(text="等待期90天。", response_metadata={})))
            result = pipeline._parse_and_optimize("测试.pdf")
            self.assertEqual(result, original)
            self.assertTrue((cache / "layout-v2/rejected-000.md").exists())

    def test_repeated_output_filter_does_not_mutate_vector_fields(self):
        store = object.__new__(InsuranceVectorStore)
        store._vector_field = ["dense", "sparse"]
        for _ in range(4):
            self.assertEqual(store._remove_forbidden_fields(["text", "dense", "sparse"]), ["text"])
        self.assertEqual(store._vector_field, ["dense", "sparse"])

    def test_short_parent_has_child_and_long_parent_is_split(self):
        product = SimpleNamespace(id=7, clause_name="测试条款.pdf")
        markdown = "# 测试条款\n## 等待期\n等待期180天。\n## 责任免除\n" + "这是责任免除的完整描述。" * 150
        parents, children = RAGPipeline(None)._chunk(markdown, product)
        self.assertEqual(len(parents), 2)
        short = [c for c in children if c.metadata["parent_id"] == str(parents[0].id)]
        long = [c for c in children if c.metadata["parent_id"] == str(parents[1].id)]
        self.assertEqual(len(short), 1)
        self.assertGreater(len(long), 1)
        self.assertEqual({c.metadata["product_id"] for c in children}, {7})
        self.assertEqual(parents[0].section_path, ["测试条款", "等待期"])
        self.assertIn("等待期180天。", short[0].page_content)

    def test_no_separator_still_splits_and_empty_document_rejected(self):
        pipeline = RAGPipeline(None)
        product = SimpleNamespace(id=7, clause_name="测试条款.pdf")
        parents, children = pipeline._chunk("字" * 1500, product)
        self.assertGreater(len(children), 1)
        self.assertTrue(all(len(c.page_content) <= 500 for c in children))
        with self.assertRaises(ValueError):
            pipeline._chunk("", product)


class RetrieverTests(unittest.IsolatedAsyncioTestCase):
    async def test_failed_child_write_preserves_existing_parents(self):
        store = SimpleNamespace(add_documents=MagicMock(side_effect=RuntimeError("embedding unavailable")), delete=MagicMock())
        pipeline = RAGPipeline(store)
        pipeline._parse_and_optimize = MagicMock(return_value="# 条款\n## 等待期\n180天")
        session = MagicMock()
        session.execute = AsyncMock()
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=session)
        context.__aexit__ = AsyncMock(return_value=False)
        session.begin.return_value = context
        with patch("app.rag.pipeline.AsyncSessionFactory", return_value=context), patch("app.rag.pipeline.ParentChunkRepository") as repo:
            repo.return_value.ids_by_product = AsyncMock(return_value=[str(uuid4())])
            repo.return_value.delete_by_product = AsyncMock()
            with self.assertRaisesRegex(RuntimeError, "embedding unavailable"):
                await pipeline.ingest(SimpleNamespace(id=7, clause_name="测试.pdf"))
            repo.return_value.delete_by_product.assert_not_awaited()
        self.assertIn('ingestion_id ==', store.delete.call_args.kwargs['expr'])

    async def test_order_deduplication_and_product_filter(self):
        first, second, stale = str(uuid4()), str(uuid4()), str(uuid4())
        store = SimpleNamespace(asimilarity_search=AsyncMock(return_value=[
            Document(page_content="a", metadata={"parent_id": first}),
            Document(page_content="a2", metadata={"parent_id": first}),
            Document(page_content="b", metadata={"parent_id": second}),
            Document(page_content="stale", metadata={"parent_id": stale}),
        ]))
        parents = [SimpleNamespace(id=second), SimpleNamespace(id=first)]
        session = MagicMock()
        session.__aenter__ = AsyncMock(return_value=object())
        session.__aexit__ = AsyncMock(return_value=False)
        with patch("app.rag.retriever.AsyncSessionFactory", return_value=session), patch(
            "app.rag.retriever.ParentChunkRepository"
        ) as repo:
            repo.return_value.query_by_ids = AsyncMock(return_value=parents)
            result = await ParentChunkRetriever(store).retrieve("等待期", 3, 7)
            self.assertEqual([p.id for p in result], [first, second])
            repo.return_value.query_by_ids.assert_awaited_once_with([first, second, stale], 7)
        self.assertEqual(store.asimilarity_search.call_args.kwargs["expr"], "product_id == 7")

    async def test_empty_result_does_not_open_database(self):
        store = SimpleNamespace(asimilarity_search=AsyncMock(return_value=[]))
        with patch("app.rag.retriever.AsyncSessionFactory") as session:
            self.assertEqual(await ParentChunkRetriever(store).retrieve("等待期", 3, 7), [])
            session.assert_not_called()

    async def test_rerank_failure_retries_rrf_with_same_product_filter(self):
        store=SimpleNamespace(asimilarity_search=AsyncMock(side_effect=[RuntimeError('reranker unavailable'),[]]))
        self.assertEqual(await ParentChunkRetriever(store).retrieve('等待期',3,7),[])
        calls=store.asimilarity_search.call_args_list
        self.assertEqual(calls[0].kwargs['expr'],calls[1].kwargs['expr'])
        self.assertEqual(calls[1].kwargs['ranker_type'],'rrf')

    async def test_citations_have_distinct_ids_across_tool_calls(self):
        parent = SimpleNamespace(product_id=7, clause_name="测试条款.pdf", section_path=["等待期"], content="180天")
        retriever = SimpleNamespace(retrieve=AsyncMock(return_value=[parent]))
        writer = MagicMock()
        with patch("app.rag.get_retriever", return_value=retriever), patch("app.agents.tools.get_stream_writer", return_value=writer):
            first = json.loads(await query_product_clause.ainvoke({"query": "等待期", "product_id": 7}))
            second = json.loads(await query_product_clause.ainvoke({"query": "等待期", "product_id": 7}))
        self.assertTrue(first.keys().isdisjoint(second.keys()))
        self.assertEqual(writer.call_args_list[0].args[0], {"type": "additional_info", "data": first})
        self.assertEqual(next(iter(first.values()))["content"], "180天")
