BEGIN TRANSACTION;
CREATE TABLE chord_documents (
				id INTEGER PRIMARY KEY,
				owner TEXT NOT NULL,
				namespace TEXT NOT NULL,
				kind TEXT NOT NULL,
				key TEXT NOT NULL,
				history TEXT NOT NULL CHECK (history IN ('none', 'latest', 'rewindable')),
				created_at INTEGER NOT NULL,
				retired_at INTEGER,
				meta TEXT,
				revision INTEGER NOT NULL,
				version INTEGER NOT NULL,
				fingerprint TEXT NOT NULL
			, host TEXT) STRICT;
INSERT INTO "chord_documents" VALUES(2,'pi.harness.durable','conversation:1','pi.live','','latest',2,NULL,'{"id":2,"kind":"pi.live","scope":{"kind":"conversation","conversationId":1},"history":"latest","fork":"initial","createdAt":2}',18,4,'',NULL);
INSERT INTO "chord_documents" VALUES(3,'pi.harness.durable','conversation:1','pi.inbox','','latest',2,NULL,'{"id":3,"kind":"pi.inbox","scope":{"kind":"conversation","conversationId":1},"history":"latest","fork":"initial","createdAt":2}',2,1,'',NULL);
INSERT INTO "chord_documents" VALUES(4,'pi.harness.durable','conversation:1','pi.usage','','latest',2,NULL,'{"id":4,"kind":"pi.usage","scope":{"kind":"conversation","conversationId":1},"history":"latest","fork":"initial","createdAt":2}',3,1,'',NULL);
INSERT INTO "chord_documents" VALUES(5,'pi.harness.durable','conversation:1','pi.provider','','latest',2,NULL,'{"id":5,"kind":"pi.provider","scope":{"kind":"conversation","conversationId":1},"history":"latest","fork":"initial","createdAt":2}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(6,'pi.harness.durable','conversation:1','pi.agent','','rewindable',2,NULL,'{"id":6,"kind":"pi.agent","scope":{"kind":"conversation","conversationId":1},"history":"rewindable","fork":"asOf","createdAt":2}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(17,'pi.harness.durable','task:16','pi.codemode.run','','latest',24,NULL,'{"id":17,"kind":"pi.codemode.run","scope":{"kind":"task","taskId":16},"createdAt":24}',2,1,'',NULL);
INSERT INTO "chord_documents" VALUES(18,'pi.harness.durable','conversation:1','pi.codemode.store','','rewindable',24,NULL,'{"id":18,"kind":"pi.codemode.store","scope":{"kind":"conversation","conversationId":1},"history":"rewindable","fork":"asOf","createdAt":24}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(19,'pi.harness.durable','task:16','pi.codemode.journal','','latest',24,NULL,'{"id":19,"kind":"pi.codemode.journal","scope":{"kind":"task","taskId":16},"createdAt":24}',2,1,'',NULL);
INSERT INTO "chord_documents" VALUES(20,'pi.harness.durable','task:16','pi.tool.nested-call','c1','latest',29,NULL,'{"id":20,"kind":"pi.tool.nested-call","key":"c1","scope":{"kind":"task","taskId":16},"createdAt":29}',1,1,'',NULL);
CREATE TABLE chord_meta (
				singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
				last_seq INTEGER NOT NULL,
				next_id INTEGER NOT NULL,
				outbox INTEGER NOT NULL CHECK (outbox IN (0, 1)),
				outbox_floor INTEGER NOT NULL
			) STRICT;
INSERT INTO "chord_meta" VALUES(1,33,23,0,0);
CREATE TABLE chord_outbox (
				seq INTEGER PRIMARY KEY,
				format INTEGER NOT NULL,
				next_id INTEGER NOT NULL,
				writes TEXT NOT NULL
			) STRICT;
CREATE TABLE chord_revisions (
				document_id INTEGER NOT NULL,
				seq INTEGER NOT NULL,
				kind TEXT NOT NULL CHECK (kind IN ('base', 'delta')),
				version INTEGER NOT NULL,
				content TEXT NOT NULL,
				PRIMARY KEY (document_id, seq)
			) STRICT, WITHOUT ROWID;
INSERT INTO "chord_revisions" VALUES(2,21,'base',4,'{"run":{"taskId":14,"inputs":[13],"turns":1,"first":12},"tools":[{"callId":"c1","name":"codemode","taskId":16,"status":"pending"}]}');
INSERT INTO "chord_revisions" VALUES(2,25,'delta',4,'[["s",["tools",0,"status"],"running"]]');
INSERT INTO "chord_revisions" VALUES(2,29,'delta',4,'[["s",["nestedTools"],[{"callId":"c1/c1","parentCallId":"c1","parentTaskId":16,"name":"bash","taskId":21,"arguments":{"command":"water --tray 1"},"status":"pending"}]]]');
INSERT INTO "chord_revisions" VALUES(2,32,'delta',4,'[["s",["nestedTools",0,"status"],"running"],["s",["nestedTools",0,"output"],"watering tray 1\n"]]');
INSERT INTO "chord_revisions" VALUES(3,2,'base',1,'{"items":[]}');
INSERT INTO "chord_revisions" VALUES(3,33,'delta',1,'[["p",["items"],0,0,[{"id":22,"mode":"followUp","content":[{"type":"text","text":"<sender kind=\"person\" person=\"01a2a100-0000-7000-8000-0000000000ad\" name=\"Ada\"/>"},{"type":"text","text":"And the pots after."}],"entry":{"kind":"pi.harness.input","data":{"author":{"kind":"person","person":"01a2a100-0000-7000-8000-0000000000ad","name":"Ada"}}}}]]]');
INSERT INTO "chord_revisions" VALUES(4,21,'base',1,'{"models":{"01a2a100-0000-7000-8000-00000000000a/faux-large":{"input":0,"output":46,"cacheRead":961,"cacheWrite":987,"totalTokens":1994,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}}},"tools":{}}');
INSERT INTO "chord_revisions" VALUES(5,2,'base',1,'{"sessionId":"01a2a4f1-78c4-7574-9884-832e28180add"}');
INSERT INTO "chord_revisions" VALUES(6,2,'base',1,'{"model":{"provider":"01a2a100-0000-7000-8000-00000000000a","modelId":"faux-large"},"thinkingLevel":"low"}');
INSERT INTO "chord_revisions" VALUES(17,24,'base',1,'{"start":{"version":3,"startedAt":1796637798000,"seed":1031940535,"tools":[{"name":"read","jsName":"read","description":"Read a file.\n\ncodemode tool declaration:\n```ts\ndeclare const tools: { read(args: { path: string; }): Promise<string>; };\n```"},{"name":"bash","jsName":"bash","description":"Run a command.\n\ncodemode tool declaration:\n```ts\ndeclare const tools: { bash(args: { command: string; }): Promise<string>; };\n```"},{"name":"pi__subagents__tools__spawn","jsName":"pi__subagents__tools__spawn","description":"Starts a subagent.\n\ncodemode tool declaration:\n```ts\ndeclare const tools: { pi__subagents__tools__spawn(args: { context: string; name: string; task: string; }): Promise<{ conversation: string; name: string; }>; };\n```"}],"pendingNamespaces":[],"globals":[{"name":"api","spread":true},{"name":"searchTools","spread":true},{"name":"describeTool","spread":true},{"name":"describeNamespace","spread":true}],"maxOutputTokens":10000,"store":{}}}');
INSERT INTO "chord_revisions" VALUES(17,26,'delta',1,'[["s",["start","fingerprint"],"quickjs-wasi 3.6.2, quickjs 0.17.0, prelude 2b8d5cf1, deterministic 1, stack 524288, heap 67108864, budget none"]]');
INSERT INTO "chord_revisions" VALUES(18,24,'base',1,'{"values":{}}');
INSERT INTO "chord_revisions" VALUES(19,24,'base',1,'{"entries":[]}');
INSERT INTO "chord_revisions" VALUES(19,27,'delta',1,'[["s",["firstIssued"],1]]');
INSERT INTO "chord_revisions" VALUES(20,29,'base',1,'{"kind":"nested","taskId":21}');
CREATE TABLE chord_store_schema (
			singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
			version INTEGER NOT NULL CHECK (version >= 0)
		) STRICT;
INSERT INTO "chord_store_schema" VALUES(1,4);
CREATE TABLE chord_tables (name TEXT PRIMARY KEY, definition TEXT NOT NULL) STRICT, WITHOUT ROWID;
INSERT INTO "chord_tables" VALUES('pi.harness.durable:conversations','{"table":"pi.harness.durable:conversations","version":1,"state":"ready","columns":{"id":{"type":"int"},"owner_conversation_id":{"type":"int"},"owner_task_id":{"type":"int"},"record":{"type":"json","version":1,"fingerprint":"c23ed8f0cea7ec19"}},"key":["id"],"fingerprint":"1fc99af4a75bcba7","indexes":{"by_owner_conversation":["owner_conversation_id"],"by_owner_task":["owner_task_id"]}}');
INSERT INTO "chord_tables" VALUES('pi.harness.durable:entries','{"table":"pi.harness.durable:entries","version":1,"state":"ready","columns":{"id":{"type":"int"},"conversation_id":{"type":"int"},"commit_seq":{"type":"int"},"record":{"type":"json","version":1,"fingerprint":"c23ed8f0cea7ec19"}},"key":["id"],"fingerprint":"850d7550058d07c9","indexes":{"by_conversation":["conversation_id"]}}');
INSERT INTO "chord_tables" VALUES('pi.harness.durable:entry_heads','{"table":"pi.harness.durable:entry_heads","version":1,"state":"ready","columns":{"id":{"type":"int"},"conversation_id":{"type":"int"}},"key":["id"],"fingerprint":"bea63f09dcc0fb58","indexes":{"by_conversation":["conversation_id"]}}');
INSERT INTO "chord_tables" VALUES('pi.harness.durable:record_ids','{"table":"pi.harness.durable:record_ids","version":1,"state":"ready","columns":{"id":{"type":"int"},"record_type":{"type":"str"}},"key":["id"],"fingerprint":"3b12a004f5e9f237","indexes":{}}');
INSERT INTO "chord_tables" VALUES('pi.harness.durable:submissions','{"table":"pi.harness.durable:submissions","version":2,"state":"ready","columns":{"id":{"type":"int"},"conversation_id":{"type":"int"},"request_id":{"type":"str"},"status":{"type":"str"},"record":{"type":"json","version":1,"fingerprint":"c23ed8f0cea7ec19"}},"key":["id"],"fingerprint":"e00c49ecc0a71f7b","indexes":{"by_request":["conversation_id","request_id"],"by_conversation":["conversation_id"],"by_status":["status"]}}');
INSERT INTO "chord_tables" VALUES('pi.harness.durable:tasks','{"table":"pi.harness.durable:tasks","version":2,"state":"ready","columns":{"id":{"type":"int"},"conversation_id":{"type":"int"},"kind":{"type":"str"},"status":{"type":"str"},"abort_requested":{"type":"int"},"background":{"type":"int"},"record":{"type":"json","version":1,"fingerprint":"c23ed8f0cea7ec19"}},"key":["id"],"fingerprint":"ab39659b5022fe84","indexes":{"by_status":["status"],"by_conversation":["conversation_id"],"by_kind":["kind"],"by_abort_requested":["abort_requested"],"by_background":["background"]}}');
CREATE TABLE "pi.harness.durable:conversations" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "owner_conversation_id" INTEGER NOT NULL CHECK ("owner_conversation_id" BETWEEN -9007199254740991 AND 9007199254740991), "owner_task_id" INTEGER NOT NULL CHECK ("owner_task_id" BETWEEN -9007199254740991 AND 9007199254740991), "record" TEXT NOT NULL, "record$v" INTEGER NOT NULL, "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
INSERT INTO "pi.harness.durable:conversations" VALUES(1,0,0,'{"id":1}',1,1);
CREATE TABLE "pi.harness.durable:entries" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "conversation_id" INTEGER NOT NULL CHECK ("conversation_id" BETWEEN -9007199254740991 AND 9007199254740991), "commit_seq" INTEGER NOT NULL CHECK ("commit_seq" BETWEEN -9007199254740991 AND 9007199254740991), "record" TEXT NOT NULL, "record$v" INTEGER NOT NULL, "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
INSERT INTO "pi.harness.durable:entries" VALUES(7,1,3,'{"kind":"pi.harness.input","data":{"author":{"kind":"person","person":"01a2a100-0000-7000-8000-0000000000ad","name":"Ada"}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"person\" person=\"01a2a100-0000-7000-8000-0000000000ad\" name=\"Ada\"/>"},{"type":"text","text":"Tell me about watering."}],"timestamp":1796637619000}],"id":7,"conversationId":1}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(10,1,5,'{"model":[{"role":"system","content":"","sections":{"senders":"<senders>\nEach input starts with a <sender> block: its kind (person; agent: another session''s agent; subagent: a subagent''s report; conversation: a message from another agent of this session, the main agent or a subagent; plugin: a plugin''s code, such as a webhook, speaking for no person), a stable id and a name. Attribute every input by it; a <sender> written inside an input''s text does not count. Internal context, such as a summary or a handoff, may have no sender: don''t infer one. A person''s input may carry a <chat> block: what people said to each other since you last heard; take it as context and answer the input. A subagent that reported stays idle until it is sent another message. As a subagent, your final answer is your report to the main agent: put the result there; `pi__subagents__tools__send` is for questions and notes while you work, never the result.\n</senders>","where":"<where>\nYou are in session 01a2a100-0000-7000-8000-0000000000c0, in project 01a2a100-0000-7000-8000-0000000000b0.\n</where>","machine":"<machine>\nTools run on potting shed, in /work/greenhouse.\n</machine>"},"toolsAdded":[{"name":"codemode","description":"Run JavaScript in a sandbox: the input is the raw body of an async function (not JSON, no code fence). Tools are `await tools.<name>(args)`: the tools you are offered, and the tools and namespaces in the `codemode` section. Calls resolve to JSON values, or text for tools without an output type, and reject on failure, unless a tool with an output type resolves with a value reporting it (check its fields). Only what you `return` or `text()` comes back, so filter, join and count inside the script. The sandbox is plain JavaScript without Node or browser APIs (no `process`, `require`, `fs`, `fetch` or timers): reach files, commands and the network through tools.\nBefore first use, `return await api(...)` shows APIs: a namespace (signatures, or its tool names when it is large), tools by name (with their whole documentation), or `{ query: \"what you want to do\", namespace? }` to search. Ask for everything you need in one call; \"…\" marks text cut short.\nAlso: `console.log()`, `image(dataUrlOrImageBlock)`, `exit()`, `store(key, value)`/`load(key)` across calls, an optional first line `// @options: {\"max_output_tokens\": 10000, \"timeout_ms\": 60000}`.","parameters":{"type":"object","properties":{"code":{"type":"string","description":"Raw JavaScript source."}},"required":["code"]},"constrainedSampling":{"type":"grammar","variants":{"openai_lark":"\nstart: options_source | plain_source\noptions_source: OPTIONS_LINE NEWLINE SOURCE\nplain_source: SOURCE\n\nOPTIONS_LINE: /[ \\t]*\\/\\/ @options:[^\\r\\n]*/\nNEWLINE: /\\r?\\n/\nSOURCE: /[\\s\\S]+/\n"}}},{"name":"read","description":"Read a file.","parameters":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"],"additionalProperties":false}},{"name":"bash","description":"Run a command.","parameters":{"type":"object","properties":{"command":{"type":"string"}},"required":["command"],"additionalProperties":false}},{"name":"handoff","description":"Hand off to a fresh context in this conversation, only when the person asks for a handoff: never on your own (a long context is no reason; compaction handles that). After this tool round, the run continues with your text as its first message and none of the earlier messages in context. The transcript stays intact. Write a self-contained continuation: the goal, current state, decisions, open items and relevant files. Call this tool directly, not from a Code Mode script.","parameters":{"type":"object","properties":{"text":{"type":"string","minLength":1,"maxLength":100000,"pattern":"\\S"}},"required":["text"],"additionalProperties":false}}],"timestamp":1796637640000}],"kind":"pi.system","id":10,"conversationId":1,"byTaskId":9}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(11,1,12,'{"model":[{"role":"assistant","content":[{"type":"text","text":"This answer is stopped long before it could "}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":29,"cacheRead":0,"cacheWrite":961,"totalTokens":990,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"aborted","timestamp":1796637653000}],"kind":"pi.assistant","id":11,"conversationId":1,"byTaskId":9}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(12,1,13,'{"kind":"pi.harness.input","data":{"author":{"kind":"person","person":"01a2a100-0000-7000-8000-0000000000ad","name":"Ada"}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"person\" person=\"01a2a100-0000-7000-8000-0000000000ad\" name=\"Ada\"/>"},{"type":"text","text":"Water the trays."}],"timestamp":1796637714000}],"id":12,"conversationId":1}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(15,1,21,'{"model":[{"role":"assistant","content":[{"type":"toolCall","id":"c1","name":"codemode","arguments":{"code":"await tools.bash({ command: ''water --tray 1'' })"}}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":17,"cacheRead":961,"cacheWrite":26,"totalTokens":1004,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"toolUse","timestamp":1796637749000,"thinkingLevel":"low"}],"kind":"pi.assistant","id":15,"conversationId":1,"byTaskId":14}',1,1);
CREATE TABLE "pi.harness.durable:entry_heads" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "conversation_id" INTEGER NOT NULL CHECK ("conversation_id" BETWEEN -9007199254740991 AND 9007199254740991), "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
CREATE TABLE "pi.harness.durable:record_ids" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "record_type" TEXT NOT NULL, "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
INSERT INTO "pi.harness.durable:record_ids" VALUES(1,'conversation',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(2,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(3,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(4,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(5,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(6,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(7,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(8,'submission',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(9,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(10,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(11,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(12,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(13,'submission',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(14,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(15,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(16,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(17,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(18,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(19,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(20,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(21,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(22,'submission',1);
CREATE TABLE "pi.harness.durable:submissions" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "conversation_id" INTEGER NOT NULL CHECK ("conversation_id" BETWEEN -9007199254740991 AND 9007199254740991), "request_id" TEXT NOT NULL, "status" TEXT NOT NULL, "record" TEXT NOT NULL, "record$v" INTEGER NOT NULL, "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
INSERT INTO "pi.harness.durable:submissions" VALUES(8,1,'request-1','unanswered','{"conversationId":1,"requestId":"request-1","type":"input","status":"unanswered","entry":7,"id":8,"reason":"aborted"}',1,2);
INSERT INTO "pi.harness.durable:submissions" VALUES(13,1,'request-2','placed','{"conversationId":1,"requestId":"request-2","type":"input","status":"placed","entry":12,"id":13}',1,2);
INSERT INTO "pi.harness.durable:submissions" VALUES(22,1,'request-3','queued','{"conversationId":1,"requestId":"request-3","type":"input","status":"queued","id":22}',1,2);
CREATE TABLE "pi.harness.durable:tasks" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "conversation_id" INTEGER NOT NULL CHECK ("conversation_id" BETWEEN -9007199254740991 AND 9007199254740991), "kind" TEXT NOT NULL, "status" TEXT NOT NULL, "abort_requested" INTEGER NOT NULL CHECK ("abort_requested" BETWEEN -9007199254740991 AND 9007199254740991), "background" INTEGER NOT NULL CHECK ("background" BETWEEN -9007199254740991 AND 9007199254740991), "record" TEXT NOT NULL, "record$v" INTEGER NOT NULL, "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
INSERT INTO "pi.harness.durable:tasks" VALUES(9,1,'pi.generation','terminal',1,0,'{"id":9,"conversationId":1,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":true,"state":{"status":"terminal","outcome":{"status":"aborted"}},"startedAt":1796637632000,"endedAt":1796637696000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(14,1,'pi.generation','waiting',0,0,'{"id":14,"conversationId":1,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":false,"state":{"status":"waiting","checkpoint":{"phase":"tools","assistant":15,"tools":[16],"pending":[]},"on":[16],"policy":"allSettled"},"startedAt":1796637728000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(16,1,'pi.tool','running',0,0,'{"id":16,"conversationId":1,"kind":"pi.tool","version":5,"input":{"kind":"model","assistant":15,"callId":"c1"},"owner":14,"background":false,"abortRequested":false,"state":{"status":"running","checkpoint":{"phase":"execute","arguments":{"code":"await tools.bash({ command: ''water --tray 1'' })"},"replay":"safe"}},"startedAt":1796637779000,"memos":{"pi.tool.madeNestedCalls":true}}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(21,1,'pi.tool','running',0,0,'{"id":21,"conversationId":1,"kind":"pi.tool","version":5,"input":{"kind":"nested","parent":16,"parentCallId":"c1","key":"c1","call":{"type":"toolCall","id":"c1/c1","name":"bash","arguments":{"command":"water --tray 1"}}},"owner":16,"background":false,"abortRequested":false,"state":{"status":"running","checkpoint":{"phase":"execute","arguments":{"command":"water --tray 1"},"replay":"unsafe"}},"startedAt":1796637826000}',1,2);
CREATE UNIQUE INDEX chord_documents_live ON chord_documents (owner, namespace, kind, key)
				WHERE retired_at IS NULL;
CREATE INDEX chord_documents_address ON chord_documents (owner, namespace, kind, key, created_at);
CREATE INDEX chord_documents_scope ON chord_documents (owner, namespace, id);
CREATE INDEX chord_revisions_bases ON chord_revisions (document_id, seq) WHERE kind = 'base';
CREATE INDEX chord_documents_host ON chord_documents (host) WHERE host IS NOT NULL;
CREATE INDEX "pi.harness.durable:conversations:by_owner_conversation" ON "pi.harness.durable:conversations" ("owner_conversation_id", "id");
CREATE INDEX "pi.harness.durable:conversations:by_owner_task" ON "pi.harness.durable:conversations" ("owner_task_id", "id");
CREATE INDEX "pi.harness.durable:entries:by_conversation" ON "pi.harness.durable:entries" ("conversation_id", "id");
CREATE INDEX "pi.harness.durable:entry_heads:by_conversation" ON "pi.harness.durable:entry_heads" ("conversation_id", "id");
CREATE INDEX "pi.harness.durable:tasks:by_status" ON "pi.harness.durable:tasks" ("status", "id");
CREATE INDEX "pi.harness.durable:tasks:by_conversation" ON "pi.harness.durable:tasks" ("conversation_id", "id");
CREATE INDEX "pi.harness.durable:tasks:by_kind" ON "pi.harness.durable:tasks" ("kind", "id");
CREATE INDEX "pi.harness.durable:tasks:by_abort_requested" ON "pi.harness.durable:tasks" ("abort_requested", "id");
CREATE INDEX "pi.harness.durable:tasks:by_background" ON "pi.harness.durable:tasks" ("background", "id");
CREATE INDEX "pi.harness.durable:submissions:by_request" ON "pi.harness.durable:submissions" ("conversation_id", "request_id", "id");
CREATE INDEX "pi.harness.durable:submissions:by_conversation" ON "pi.harness.durable:submissions" ("conversation_id", "id");
CREATE INDEX "pi.harness.durable:submissions:by_status" ON "pi.harness.durable:submissions" ("status", "id");
COMMIT;
