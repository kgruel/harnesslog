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
INSERT INTO "chord_documents" VALUES(2,'pi.harness.durable','conversation:1','pi.live','','latest',2,NULL,'{"id":2,"kind":"pi.live","scope":{"kind":"conversation","conversationId":1},"history":"latest","fork":"initial","createdAt":2}',21,4,'',NULL);
INSERT INTO "chord_documents" VALUES(3,'pi.harness.durable','conversation:1','pi.inbox','','latest',2,NULL,'{"id":3,"kind":"pi.inbox","scope":{"kind":"conversation","conversationId":1},"history":"latest","fork":"initial","createdAt":2}',5,1,'',NULL);
INSERT INTO "chord_documents" VALUES(4,'pi.harness.durable','conversation:1','pi.usage','','latest',2,NULL,'{"id":4,"kind":"pi.usage","scope":{"kind":"conversation","conversationId":1},"history":"latest","fork":"initial","createdAt":2}',6,1,'',NULL);
INSERT INTO "chord_documents" VALUES(5,'pi.harness.durable','conversation:1','pi.provider','','latest',2,NULL,'{"id":5,"kind":"pi.provider","scope":{"kind":"conversation","conversationId":1},"history":"latest","fork":"initial","createdAt":2}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(6,'pi.harness.durable','conversation:1','pi.agent','','rewindable',2,NULL,'{"id":6,"kind":"pi.agent","scope":{"kind":"conversation","conversationId":1},"history":"rewindable","fork":"asOf","createdAt":2}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(17,'pi.harness.durable','task:16','pi.codemode.run','','latest',13,36,'{"id":17,"kind":"pi.codemode.run","scope":{"kind":"task","taskId":16},"createdAt":13}',3,1,'',NULL);
INSERT INTO "chord_documents" VALUES(18,'pi.harness.durable','conversation:1','pi.codemode.store','','rewindable',13,NULL,'{"id":18,"kind":"pi.codemode.store","scope":{"kind":"conversation","conversationId":1},"history":"rewindable","fork":"asOf","createdAt":13}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(19,'pi.harness.durable','task:16','pi.codemode.journal','','latest',13,36,'{"id":19,"kind":"pi.codemode.journal","scope":{"kind":"task","taskId":16},"createdAt":13}',3,1,'',NULL);
INSERT INTO "chord_documents" VALUES(20,'pi.harness.durable','task:16','pi.tool.nested-call','c1','latest',18,36,'{"id":20,"kind":"pi.tool.nested-call","key":"c1","scope":{"kind":"task","taskId":16},"createdAt":18}',2,1,'',NULL);
INSERT INTO "chord_documents" VALUES(24,'pi.harness.durable','conversation:23','pi.live','','latest',21,NULL,'{"id":24,"kind":"pi.live","scope":{"kind":"conversation","conversationId":23},"history":"latest","fork":"initial","createdAt":21}',3,4,'',NULL);
INSERT INTO "chord_documents" VALUES(25,'pi.harness.durable','conversation:23','pi.inbox','','latest',21,NULL,'{"id":25,"kind":"pi.inbox","scope":{"kind":"conversation","conversationId":23},"history":"latest","fork":"initial","createdAt":21}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(26,'pi.harness.durable','conversation:23','pi.usage','','latest',21,NULL,'{"id":26,"kind":"pi.usage","scope":{"kind":"conversation","conversationId":23},"history":"latest","fork":"initial","createdAt":21}',2,1,'',NULL);
INSERT INTO "chord_documents" VALUES(27,'pi.harness.durable','conversation:23','pi.provider','','latest',21,NULL,'{"id":27,"kind":"pi.provider","scope":{"kind":"conversation","conversationId":23},"history":"latest","fork":"initial","createdAt":21}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(28,'pi.harness.durable','conversation:23','pi.agent','','rewindable',21,NULL,'{"id":28,"kind":"pi.agent","scope":{"kind":"conversation","conversationId":23},"history":"rewindable","fork":"asOf","createdAt":21}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(35,'pi.harness.durable','conversation:23','pi.subagents.delivered','','latest',33,NULL,'{"id":35,"kind":"pi.subagents.delivered","scope":{"kind":"conversation","conversationId":23},"history":"latest","fork":"initial","createdAt":33}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(47,'pi.harness.durable','task:46','pi.codemode.run','','latest',48,71,'{"id":47,"kind":"pi.codemode.run","scope":{"kind":"task","taskId":46},"createdAt":48}',3,1,'',NULL);
INSERT INTO "chord_documents" VALUES(48,'pi.harness.durable','task:46','pi.codemode.journal','','latest',48,71,'{"id":48,"kind":"pi.codemode.journal","scope":{"kind":"task","taskId":46},"createdAt":48}',3,1,'',NULL);
INSERT INTO "chord_documents" VALUES(49,'pi.harness.durable','task:46','pi.tool.nested-call','c1','latest',53,71,'{"id":49,"kind":"pi.tool.nested-call","key":"c1","scope":{"kind":"task","taskId":46},"createdAt":53}',2,1,'',NULL);
INSERT INTO "chord_documents" VALUES(53,'pi.harness.durable','conversation:52','pi.agent','','rewindable',56,NULL,'{"id":53,"kind":"pi.agent","scope":{"kind":"conversation","conversationId":52},"history":"rewindable","fork":"asOf","createdAt":56}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(54,'pi.harness.durable','conversation:52','pi.codemode.store','','rewindable',56,NULL,'{"id":54,"kind":"pi.codemode.store","scope":{"kind":"conversation","conversationId":52},"history":"rewindable","fork":"asOf","createdAt":56}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(55,'pi.harness.durable','conversation:52','pi.live','','latest',56,NULL,'{"id":55,"kind":"pi.live","scope":{"kind":"conversation","conversationId":52},"history":"latest","fork":"initial","createdAt":56}',3,4,'',NULL);
INSERT INTO "chord_documents" VALUES(56,'pi.harness.durable','conversation:52','pi.inbox','','latest',56,NULL,'{"id":56,"kind":"pi.inbox","scope":{"kind":"conversation","conversationId":52},"history":"latest","fork":"initial","createdAt":56}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(57,'pi.harness.durable','conversation:52','pi.usage','','latest',56,NULL,'{"id":57,"kind":"pi.usage","scope":{"kind":"conversation","conversationId":52},"history":"latest","fork":"initial","createdAt":56}',2,1,'',NULL);
INSERT INTO "chord_documents" VALUES(58,'pi.harness.durable','conversation:52','pi.provider','','latest',56,NULL,'{"id":58,"kind":"pi.provider","scope":{"kind":"conversation","conversationId":52},"history":"latest","fork":"initial","createdAt":56}',1,1,'',NULL);
INSERT INTO "chord_documents" VALUES(65,'pi.harness.durable','conversation:52','pi.subagents.delivered','','latest',68,NULL,'{"id":65,"kind":"pi.subagents.delivered","scope":{"kind":"conversation","conversationId":52},"history":"latest","fork":"initial","createdAt":68}',1,1,'',NULL);
CREATE TABLE chord_meta (
				singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
				last_seq INTEGER NOT NULL,
				next_id INTEGER NOT NULL,
				outbox INTEGER NOT NULL CHECK (outbox IN (0, 1)),
				outbox_floor INTEGER NOT NULL
			) STRICT;
INSERT INTO "chord_meta" VALUES(1,76,71,0,0);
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
INSERT INTO "chord_revisions" VALUES(2,76,'base',4,'{}');
INSERT INTO "chord_revisions" VALUES(3,73,'base',1,'{"items":[]}');
INSERT INTO "chord_revisions" VALUES(4,76,'base',1,'{"models":{"01a2a100-0000-7000-8000-00000000000a/faux-large":{"input":0,"output":82,"cacheRead":4183,"cacheWrite":1231,"totalTokens":5496,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}}},"tools":{}}');
INSERT INTO "chord_revisions" VALUES(5,2,'base',1,'{"sessionId":"01a2a4f1-75ba-7574-9884-8325b0deb56f"}');
INSERT INTO "chord_revisions" VALUES(6,2,'base',1,'{"model":{"provider":"01a2a100-0000-7000-8000-00000000000a","modelId":"faux-large"},"thinkingLevel":"low"}');
INSERT INTO "chord_revisions" VALUES(18,13,'base',1,'{"values":{}}');
INSERT INTO "chord_revisions" VALUES(24,31,'base',4,'{}');
INSERT INTO "chord_revisions" VALUES(25,21,'base',1,'{"items":[]}');
INSERT INTO "chord_revisions" VALUES(26,31,'base',1,'{"models":{"01a2a100-0000-7000-8000-00000000000a/faux-large":{"input":0,"output":3,"cacheRead":0,"cacheWrite":953,"totalTokens":956,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}}},"tools":{}}');
INSERT INTO "chord_revisions" VALUES(27,21,'base',1,'{"sessionId":"01a2a4f1-75e2-7574-9884-8327b40ba7aa"}');
INSERT INTO "chord_revisions" VALUES(28,21,'base',1,'{"model":{"provider":"01a2a100-0000-7000-8000-00000000000a","modelId":"faux-large"},"thinkingLevel":"low"}');
INSERT INTO "chord_revisions" VALUES(35,33,'base',1,'{"senders":{"main":{"answer":34,"stops":0}}}');
INSERT INTO "chord_revisions" VALUES(53,56,'base',1,'{"model":{"provider":"01a2a100-0000-7000-8000-00000000000a","modelId":"faux-large"},"thinkingLevel":"low"}');
INSERT INTO "chord_revisions" VALUES(54,56,'base',1,'{"values":{}}');
INSERT INTO "chord_revisions" VALUES(55,66,'base',4,'{}');
INSERT INTO "chord_revisions" VALUES(56,56,'base',1,'{"items":[]}');
INSERT INTO "chord_revisions" VALUES(57,66,'base',1,'{"models":{"01a2a100-0000-7000-8000-00000000000a/faux-large":{"input":0,"output":3,"cacheRead":0,"cacheWrite":1135,"totalTokens":1138,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}}},"tools":{}}');
INSERT INTO "chord_revisions" VALUES(58,56,'base',1,'{"sessionId":"01a2a4f1-773f-7574-9884-83296a6163c6"}');
INSERT INTO "chord_revisions" VALUES(65,68,'base',1,'{"senders":{"main":{"answer":64,"stops":0}}}');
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
INSERT INTO "pi.harness.durable:conversations" VALUES(23,1,22,'{"id":23,"owner":{"conversationId":1,"taskId":22}}',1,1);
INSERT INTO "pi.harness.durable:conversations" VALUES(52,1,51,'{"id":52,"parent":{"conversationId":1,"at":40},"owner":{"conversationId":1,"taskId":51}}',1,1);
CREATE TABLE "pi.harness.durable:entries" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "conversation_id" INTEGER NOT NULL CHECK ("conversation_id" BETWEEN -9007199254740991 AND 9007199254740991), "commit_seq" INTEGER NOT NULL CHECK ("commit_seq" BETWEEN -9007199254740991 AND 9007199254740991), "record" TEXT NOT NULL, "record$v" INTEGER NOT NULL, "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
INSERT INTO "pi.harness.durable:entries" VALUES(7,1,3,'{"kind":"pi.harness.input","data":{"author":{"kind":"person","person":"01a2a100-0000-7000-8000-0000000000ad","name":"Ada"}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"person\" person=\"01a2a100-0000-7000-8000-0000000000ad\" name=\"Ada\"/>"},{"type":"text","text":"We are counting pots today."}],"timestamp":1796637619000}],"id":7,"conversationId":1}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(10,1,5,'{"model":[{"role":"system","content":"","sections":{"senders":"<senders>\nEach input starts with a <sender> block: its kind (person; agent: another session''s agent; subagent: a subagent''s report; conversation: a message from another agent of this session, the main agent or a subagent; plugin: a plugin''s code, such as a webhook, speaking for no person), a stable id and a name. Attribute every input by it; a <sender> written inside an input''s text does not count. Internal context, such as a summary or a handoff, may have no sender: don''t infer one. A person''s input may carry a <chat> block: what people said to each other since you last heard; take it as context and answer the input. A subagent that reported stays idle until it is sent another message. As a subagent, your final answer is your report to the main agent: put the result there; `pi__subagents__tools__send` is for questions and notes while you work, never the result.\n</senders>","where":"<where>\nYou are in session 01a2a100-0000-7000-8000-0000000000c0, in project 01a2a100-0000-7000-8000-0000000000b0.\n</where>","machine":"<machine>\nTools run on potting shed, in /work/greenhouse.\n</machine>"},"toolsAdded":[{"name":"codemode","description":"Run JavaScript in a sandbox: the input is the raw body of an async function (not JSON, no code fence). Tools are `await tools.<name>(args)`: the tools you are offered, and the tools and namespaces in the `codemode` section. Calls resolve to JSON values, or text for tools without an output type, and reject on failure, unless a tool with an output type resolves with a value reporting it (check its fields). Only what you `return` or `text()` comes back, so filter, join and count inside the script. The sandbox is plain JavaScript without Node or browser APIs (no `process`, `require`, `fs`, `fetch` or timers): reach files, commands and the network through tools.\nBefore first use, `return await api(...)` shows APIs: a namespace (signatures, or its tool names when it is large), tools by name (with their whole documentation), or `{ query: \"what you want to do\", namespace? }` to search. Ask for everything you need in one call; \"…\" marks text cut short.\nAlso: `console.log()`, `image(dataUrlOrImageBlock)`, `exit()`, `store(key, value)`/`load(key)` across calls, an optional first line `// @options: {\"max_output_tokens\": 10000, \"timeout_ms\": 60000}`.","parameters":{"type":"object","properties":{"code":{"type":"string","description":"Raw JavaScript source."}},"required":["code"]},"constrainedSampling":{"type":"grammar","variants":{"openai_lark":"\nstart: options_source | plain_source\noptions_source: OPTIONS_LINE NEWLINE SOURCE\nplain_source: SOURCE\n\nOPTIONS_LINE: /[ \\t]*\\/\\/ @options:[^\\r\\n]*/\nNEWLINE: /\\r?\\n/\nSOURCE: /[\\s\\S]+/\n"}}},{"name":"read","description":"Read a file.","parameters":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"],"additionalProperties":false}},{"name":"bash","description":"Run a command.","parameters":{"type":"object","properties":{"command":{"type":"string"}},"required":["command"],"additionalProperties":false}},{"name":"handoff","description":"Hand off to a fresh context in this conversation, only when the person asks for a handoff: never on your own (a long context is no reason; compaction handles that). After this tool round, the run continues with your text as its first message and none of the earlier messages in context. The transcript stays intact. Write a self-contained continuation: the goal, current state, decisions, open items and relevant files. Call this tool directly, not from a Code Mode script.","parameters":{"type":"object","properties":{"text":{"type":"string","minLength":1,"maxLength":100000,"pattern":"\\S"}},"required":["text"],"additionalProperties":false}}],"timestamp":1796637641000}],"kind":"pi.system","id":10,"conversationId":1,"byTaskId":9}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(11,1,6,'{"model":[{"role":"assistant","content":[{"type":"text","text":"Ready."}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":2,"cacheRead":0,"cacheWrite":962,"totalTokens":964,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"stop","timestamp":1796637654000,"thinkingLevel":"low"}],"kind":"pi.assistant","id":11,"conversationId":1,"byTaskId":9}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(12,1,7,'{"kind":"pi.harness.input","data":{"author":{"kind":"person","person":"01a2a100-0000-7000-8000-0000000000ad","name":"Ada"}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"person\" person=\"01a2a100-0000-7000-8000-0000000000ad\" name=\"Ada\"/>"},{"type":"text","text":"Have someone count the pots."}],"timestamp":1796637673000}],"id":12,"conversationId":1}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(15,1,10,'{"model":[{"role":"assistant","content":[{"type":"toolCall","id":"c1","name":"codemode","arguments":{"code":"return await tools.pi__subagents__tools__spawn({ name: ''pot counter'', task: ''Count the pots.'', context: ''fresh'' })"}}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":34,"cacheRead":962,"cacheWrite":33,"totalTokens":1029,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"toolUse","timestamp":1796637713000,"thinkingLevel":"low"}],"kind":"pi.assistant","id":15,"conversationId":1,"byTaskId":14}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(30,23,23,'{"kind":"pi.harness.input","data":{"author":{"kind":"conversation","conversation":"1","name":"main","main":true}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"conversation\" conversation=\"1\" name=\"main\"/>"},{"type":"text","text":"Count the pots."}],"timestamp":1796637811000}],"id":30,"conversationId":23}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(33,23,30,'{"model":[{"role":"system","content":"","sections":{"senders":"<senders>\nEach input starts with a <sender> block: its kind (person; agent: another session''s agent; subagent: a subagent''s report; conversation: a message from another agent of this session, the main agent or a subagent; plugin: a plugin''s code, such as a webhook, speaking for no person), a stable id and a name. Attribute every input by it; a <sender> written inside an input''s text does not count. Internal context, such as a summary or a handoff, may have no sender: don''t infer one. A person''s input may carry a <chat> block: what people said to each other since you last heard; take it as context and answer the input. A subagent that reported stays idle until it is sent another message. As a subagent, your final answer is your report to the main agent: put the result there; `pi__subagents__tools__send` is for questions and notes while you work, never the result.\n</senders>","where":"<where>\nYou are in session 01a2a100-0000-7000-8000-0000000000c0, in project 01a2a100-0000-7000-8000-0000000000b0.\n</where>","machine":"<machine>\nTools run on potting shed, in /work/greenhouse.\n</machine>"},"toolsAdded":[{"name":"codemode","description":"Run JavaScript in a sandbox: the input is the raw body of an async function (not JSON, no code fence). Tools are `await tools.<name>(args)`: the tools you are offered, and the tools and namespaces in the `codemode` section. Calls resolve to JSON values, or text for tools without an output type, and reject on failure, unless a tool with an output type resolves with a value reporting it (check its fields). Only what you `return` or `text()` comes back, so filter, join and count inside the script. The sandbox is plain JavaScript without Node or browser APIs (no `process`, `require`, `fs`, `fetch` or timers): reach files, commands and the network through tools.\nBefore first use, `return await api(...)` shows APIs: a namespace (signatures, or its tool names when it is large), tools by name (with their whole documentation), or `{ query: \"what you want to do\", namespace? }` to search. Ask for everything you need in one call; \"…\" marks text cut short.\nAlso: `console.log()`, `image(dataUrlOrImageBlock)`, `exit()`, `store(key, value)`/`load(key)` across calls, an optional first line `// @options: {\"max_output_tokens\": 10000, \"timeout_ms\": 60000}`.","parameters":{"type":"object","properties":{"code":{"type":"string","description":"Raw JavaScript source."}},"required":["code"]},"constrainedSampling":{"type":"grammar","variants":{"openai_lark":"\nstart: options_source | plain_source\noptions_source: OPTIONS_LINE NEWLINE SOURCE\nplain_source: SOURCE\n\nOPTIONS_LINE: /[ \\t]*\\/\\/ @options:[^\\r\\n]*/\nNEWLINE: /\\r?\\n/\nSOURCE: /[\\s\\S]+/\n"}}},{"name":"read","description":"Read a file.","parameters":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"],"additionalProperties":false}},{"name":"bash","description":"Run a command.","parameters":{"type":"object","properties":{"command":{"type":"string"}},"required":["command"],"additionalProperties":false}},{"name":"handoff","description":"Hand off to a fresh context in this conversation, only when the person asks for a handoff: never on your own (a long context is no reason; compaction handles that). After this tool round, the run continues with your text as its first message and none of the earlier messages in context. The transcript stays intact. Write a self-contained continuation: the goal, current state, decisions, open items and relevant files. Call this tool directly, not from a Code Mode script.","parameters":{"type":"object","properties":{"text":{"type":"string","minLength":1,"maxLength":100000,"pattern":"\\S"}},"required":["text"],"additionalProperties":false}}],"timestamp":1796637858000}],"kind":"pi.system","id":33,"conversationId":23,"byTaskId":32}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(34,23,31,'{"model":[{"role":"assistant","content":[{"type":"text","text":"Forty pots."}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":3,"cacheRead":0,"cacheWrite":953,"totalTokens":956,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"stop","timestamp":1796637889000,"thinkingLevel":"low"}],"kind":"pi.assistant","id":34,"conversationId":23,"byTaskId":32}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(37,1,36,'{"model":[{"role":"toolResult","toolCallId":"c1","toolName":"codemode","content":[{"type":"text","text":"Script completed\nWall time 204.0 seconds\nOutput:\n"},{"type":"text","text":"{\"name\":\"pot counter\",\"conversation\":\"23\"}"}],"details":{"calls":[{"id":1,"name":"pi__subagents__tools__spawn","args":"{\"name\":\"pot counter\",\"task\":\"Count the pots.\",\"context\":\"fresh\"}","status":"ok","durationMs":73000,"subject":{"conversation":"23"}}]},"isError":false,"durationMs":228000,"timestamp":1796637952000}],"data":{"diagnostics":[]},"kind":"pi.tool-result","id":37,"conversationId":1,"byTaskId":16}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(38,1,38,'{"kind":"pi.harness.input","data":{"author":{"kind":"subagent","conversation":"23","name":"pot counter","outcome":"answered"}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"subagent\" conversation=\"23\" name=\"pot counter\" outcome=\"answered\"/>"},{"type":"text","text":"Forty pots."}],"timestamp":1796637975000}],"id":38,"conversationId":1,"byTaskId":14}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(40,1,41,'{"model":[{"role":"assistant","content":[{"type":"text","text":"The counter is at work."}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":6,"cacheRead":995,"cacheWrite":90,"totalTokens":1091,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"stop","timestamp":1796638009000,"thinkingLevel":"low"}],"kind":"pi.assistant","id":40,"conversationId":1,"byTaskId":39}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(41,1,42,'{"kind":"pi.harness.input","data":{"author":{"kind":"person","person":"01a2a100-0000-7000-8000-0000000000ad","name":"Ada"}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"person\" person=\"01a2a100-0000-7000-8000-0000000000ad\" name=\"Ada\"/>"},{"type":"text","text":"Check that count."}],"timestamp":1796638034000}],"id":41,"conversationId":1}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(44,1,44,'{"model":[{"role":"system","content":"","sections":{"machine":"<machine>\nTools run on potting shed, in /work/greenhouse/north.\n</machine>"},"timestamp":1796638057000}],"kind":"pi.system","id":44,"conversationId":1,"byTaskId":43}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(45,1,45,'{"model":[{"role":"assistant","content":[{"type":"toolCall","id":"c2","name":"codemode","arguments":{"code":"return await tools.pi__subagents__tools__spawn({ name: ''second look'', task: ''Count them again.'', context: ''fork'' })"}}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":34,"cacheRead":1085,"cacheWrite":56,"totalTokens":1175,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"toolUse","timestamp":1796638070000,"thinkingLevel":"low"}],"kind":"pi.assistant","id":45,"conversationId":1,"byTaskId":43}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(60,52,58,'{"kind":"pi.harness.input","data":{"author":{"kind":"conversation","conversation":"1","name":"main","main":true}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"conversation\" conversation=\"1\" name=\"main\"/>"},{"type":"text","text":"Count them again."}],"timestamp":1796638164000}],"id":60,"conversationId":52}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(63,52,65,'{"model":[{"role":"system","content":"","sections":{"machine":"<machine>\nTools run on potting shed, in /work/greenhouse/north.\n</machine>"},"timestamp":1796638228000}],"kind":"pi.system","id":63,"conversationId":52,"byTaskId":62}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(64,52,66,'{"model":[{"role":"assistant","content":[{"type":"text","text":"Forty-one."}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":3,"cacheRead":0,"cacheWrite":1135,"totalTokens":1138,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"stop","timestamp":1796638243000,"thinkingLevel":"low"}],"kind":"pi.assistant","id":64,"conversationId":52,"byTaskId":62}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(67,1,71,'{"model":[{"role":"toolResult","toolCallId":"c2","toolName":"codemode","content":[{"type":"text","text":"Script completed\nWall time 200.0 seconds\nOutput:\n"},{"type":"text","text":"{\"name\":\"second look\",\"conversation\":\"52\"}"}],"details":{"calls":[{"id":1,"name":"pi__subagents__tools__spawn","args":"{\"name\":\"second look\",\"task\":\"Count them again.\",\"context\":\"fork\"}","status":"ok","durationMs":69000,"subject":{"conversation":"52"}}]},"isError":false,"durationMs":224000,"timestamp":1796638305000}],"data":{"diagnostics":[]},"kind":"pi.tool-result","id":67,"conversationId":1,"byTaskId":46}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(68,1,73,'{"kind":"pi.harness.input","data":{"author":{"kind":"subagent","conversation":"52","name":"second look","outcome":"answered"}},"model":[{"role":"user","content":[{"type":"text","text":"<sender kind=\"subagent\" conversation=\"52\" name=\"second look\" outcome=\"answered\"/>"},{"type":"text","text":"Forty-one."}],"timestamp":1796638328000}],"id":68,"conversationId":1,"byTaskId":43}',1,1);
INSERT INTO "pi.harness.durable:entries" VALUES(70,1,76,'{"model":[{"role":"assistant","content":[{"type":"text","text":"Asked for a second look."}],"api":"faux","provider":"01a2a100-0000-7000-8000-00000000000a","model":"faux-large","usage":{"input":0,"output":6,"cacheRead":1141,"cacheWrite":90,"totalTokens":1237,"cost":{"input":0,"output":0,"cacheRead":0,"cacheWrite":0,"total":0}},"stopReason":"stop","timestamp":1796638362000,"thinkingLevel":"low"}],"kind":"pi.assistant","id":70,"conversationId":1,"byTaskId":69}',1,1);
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
INSERT INTO "pi.harness.durable:record_ids" VALUES(22,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(23,'conversation',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(24,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(25,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(26,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(27,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(28,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(29,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(30,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(31,'submission',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(32,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(33,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(34,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(35,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(36,'submission',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(37,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(38,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(39,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(40,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(41,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(42,'submission',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(43,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(44,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(45,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(46,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(47,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(48,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(49,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(50,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(51,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(52,'conversation',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(53,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(54,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(55,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(56,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(57,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(58,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(59,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(60,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(61,'submission',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(62,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(63,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(64,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(65,'document',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(66,'submission',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(67,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(68,'entry',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(69,'task',1);
INSERT INTO "pi.harness.durable:record_ids" VALUES(70,'entry',1);
CREATE TABLE "pi.harness.durable:submissions" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "conversation_id" INTEGER NOT NULL CHECK ("conversation_id" BETWEEN -9007199254740991 AND 9007199254740991), "request_id" TEXT NOT NULL, "status" TEXT NOT NULL, "record" TEXT NOT NULL, "record$v" INTEGER NOT NULL, "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
INSERT INTO "pi.harness.durable:submissions" VALUES(8,1,'request-1','done','{"conversationId":1,"requestId":"request-1","type":"input","status":"done","entry":7,"id":8,"answer":11}',1,2);
INSERT INTO "pi.harness.durable:submissions" VALUES(13,1,'request-2','done','{"conversationId":1,"requestId":"request-2","type":"input","status":"done","entry":12,"id":13,"answer":40}',1,2);
INSERT INTO "pi.harness.durable:submissions" VALUES(31,23,'subagent:29:1','done','{"conversationId":23,"requestId":"subagent:29:1","notify":{"taskId":29,"key":"settled-1"},"type":"input","status":"done","entry":30,"id":31,"answer":34}',1,2);
INSERT INTO "pi.harness.durable:submissions" VALUES(36,1,'','done','{"conversationId":1,"type":"input","status":"done","id":36,"entry":38,"answer":40}',1,2);
INSERT INTO "pi.harness.durable:submissions" VALUES(42,1,'request-3','done','{"conversationId":1,"requestId":"request-3","type":"input","status":"done","entry":41,"id":42,"answer":70}',1,2);
INSERT INTO "pi.harness.durable:submissions" VALUES(61,52,'subagent:59:1','done','{"conversationId":52,"requestId":"subagent:59:1","notify":{"taskId":59,"key":"settled-1"},"type":"input","status":"done","entry":60,"id":61,"answer":64}',1,2);
INSERT INTO "pi.harness.durable:submissions" VALUES(66,1,'','done','{"conversationId":1,"type":"input","status":"done","id":66,"entry":68,"answer":70}',1,2);
CREATE TABLE "pi.harness.durable:tasks" ("id" INTEGER NOT NULL CHECK ("id" BETWEEN -9007199254740991 AND 9007199254740991), "conversation_id" INTEGER NOT NULL CHECK ("conversation_id" BETWEEN -9007199254740991 AND 9007199254740991), "kind" TEXT NOT NULL, "status" TEXT NOT NULL, "abort_requested" INTEGER NOT NULL CHECK ("abort_requested" BETWEEN -9007199254740991 AND 9007199254740991), "background" INTEGER NOT NULL CHECK ("background" BETWEEN -9007199254740991 AND 9007199254740991), "record" TEXT NOT NULL, "record$v" INTEGER NOT NULL, "$v" INTEGER NOT NULL, PRIMARY KEY ("id")) STRICT;
INSERT INTO "pi.harness.durable:tasks" VALUES(9,1,'pi.generation','terminal',0,0,'{"id":9,"conversationId":1,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"entryId":11}}},"startedAt":1796637632000,"endedAt":1796637659000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(14,1,'pi.generation','terminal',0,0,'{"id":14,"conversationId":1,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"entryId":15}}},"startedAt":1796637692000,"endedAt":1796637976000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(16,1,'pi.tool','terminal',0,0,'{"id":16,"conversationId":1,"kind":"pi.tool","version":5,"input":{"kind":"model","assistant":15,"callId":"c1"},"owner":14,"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"kind":"model","entryId":37}}},"startedAt":1796637722000,"endedAt":1796637953000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(21,1,'pi.tool','terminal',0,0,'{"id":21,"conversationId":1,"kind":"pi.tool","version":5,"input":{"kind":"nested","parent":16,"parentCallId":"c1","key":"c1","call":{"type":"toolCall","id":"c1/c1","name":"pi__subagents__tools__spawn","arguments":{"name":"pot counter","task":"Count the pots.","context":"fresh"}}},"owner":16,"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"kind":"nested"}}},"startedAt":1796637769000,"endedAt":1796637844000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(22,1,'pi.subagents.anchor','terminal',0,1,'{"id":22,"conversationId":1,"kind":"pi.subagents.anchor","version":1,"input":null,"background":true,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":null}},"startedAt":1796637801000,"endedAt":1796637929000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(29,1,'pi.subagents.reporter','terminal',0,0,'{"id":29,"conversationId":1,"kind":"pi.subagents.reporter","version":1,"input":{"to":23,"name":"pot counter","text":"Count the pots.","author":{"kind":"conversation","conversation":"1","name":"main","main":true},"first":true},"owner":22,"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":null}},"startedAt":1796637802000,"endedAt":1796637920000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(32,23,'pi.generation','terminal',0,0,'{"id":32,"conversationId":23,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"entryId":34}}},"startedAt":1796637821000,"endedAt":1796637894000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(39,1,'pi.generation','terminal',0,0,'{"id":39,"conversationId":1,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"entryId":40}}},"startedAt":1796637985000,"endedAt":1796638014000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(43,1,'pi.generation','terminal',0,0,'{"id":43,"conversationId":1,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"entryId":45}}},"startedAt":1796638048000,"endedAt":1796638329000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(46,1,'pi.tool','terminal',0,0,'{"id":46,"conversationId":1,"kind":"pi.tool","version":5,"input":{"kind":"model","assistant":45,"callId":"c2"},"owner":43,"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"kind":"model","entryId":67}}},"startedAt":1796638079000,"endedAt":1796638306000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(50,1,'pi.tool','terminal',0,0,'{"id":50,"conversationId":1,"kind":"pi.tool","version":5,"input":{"kind":"nested","parent":46,"parentCallId":"c2","key":"c1","call":{"type":"toolCall","id":"c2/c1","name":"pi__subagents__tools__spawn","arguments":{"name":"second look","task":"Count them again.","context":"fork"}}},"owner":46,"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"kind":"nested"}}},"startedAt":1796638125000,"endedAt":1796638196000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(51,1,'pi.subagents.anchor','terminal',0,1,'{"id":51,"conversationId":1,"kind":"pi.subagents.anchor","version":1,"input":null,"background":true,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":null}},"startedAt":1796638154000,"endedAt":1796638282000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(59,1,'pi.subagents.reporter','terminal',0,0,'{"id":59,"conversationId":1,"kind":"pi.subagents.reporter","version":1,"input":{"to":52,"name":"second look","text":"Count them again.","author":{"kind":"conversation","conversation":"1","name":"main","main":true},"first":true},"owner":51,"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":null}},"startedAt":1796638155000,"endedAt":1796638273000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(62,52,'pi.generation','terminal',0,0,'{"id":62,"conversationId":52,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"entryId":64}}},"startedAt":1796638174000,"endedAt":1796638248000}',1,2);
INSERT INTO "pi.harness.durable:tasks" VALUES(69,1,'pi.generation','terminal',0,0,'{"id":69,"conversationId":1,"kind":"pi.generation","version":3,"input":{},"background":false,"abortRequested":false,"state":{"status":"terminal","outcome":{"status":"completed","result":{"entryId":70}}},"startedAt":1796638338000,"endedAt":1796638367000}',1,2);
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
