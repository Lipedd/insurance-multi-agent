"""理赔咨询子图：查询当前用户记录、检索条款，不执行赔付审批。"""
from langchain.agents import create_agent
from langchain.chat_models import init_chat_model
from app.agents.schemas import InsuranceAgentContext
from app.agents.tools import query_customer_claims, query_product_clause, query_candidate_products
from app.core.config import settings


def init_claim_agent():
    model = init_chat_model(model=settings.llm.chat_model, model_provider="deepseek",
                            api_key=settings.llm.api_key,
                            extra_body={"thinking": {"type": "disabled"}})
    return create_agent(model=model,
        tools=[query_customer_claims, query_product_clause, query_candidate_products],
        context_schema=InsuranceAgentContext, checkpointer=True,
        system_prompt="""你是保险理赔咨询助手。查询保单/理赔进度必须先调用query_customer_claims，
        仅依据工具返回的当前用户记录，不编造进度。具体责任、材料、流程先按产品ID查条款，
        使用query_product_clause返回的原文并在事实后注明[source_id]。
        无记录或未检索到条款要明确说明，可追问产品或保单。不保证赔付，不声称已报案、
        已审批或已联系人工；本系统是教学演示，只提供查询和咨询。回复简洁。""")
