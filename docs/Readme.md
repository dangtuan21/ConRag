# ConRAG (Confluence RAG)

A question-answering assistant that answers project questions from Confluence documentation, with citations, and routes unanswered questions to the owning team's Question Queue.

See [Requirement.md](./Requirement.md) for the full requirements.

Profits
- To answer a question, people from many teams need to create many chat group, eg HR group, ProjectA+B+C group.
Then members add to those group to ask question about a topic.
- When a team member wants to answer a question, he need to search in Confluence for a topic using Confluence Search box. That is text search, not AI (or sematic) search. 
- Current Questions + Answers are in MS Teams and they don't become a company Knowledge base. They can be missed. ConRAG will add it to the KnowledgeBase to avoid the missing.
- Some question needs a support ticket to be investigated and answered. It really takes time. 
- No unified (centralized) place for different storages. Means, we may have Confluence, Jira, Notion, Github, Sharepoint, departments websites (HR, Resources, Policies...), Chat (Slack, MS Teams, Zoom) , files...which store company knowledge base. So when a user want to search something, he/she needs to look into many resources.
- In MS Teams chat, there is a ConRAG chatter. It may see the conversation and answer after it checks the KnowlegeBase.
