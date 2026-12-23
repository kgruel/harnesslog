// Writes the sessions the pi_roam goldens hold, with an installed Pi Roam's own code: Durable's harness on Chord's
// store, as Pi Roam's session worker opens them (plugins/harness/runtime.ts), and the plugins' own inputs, chat,
// requests, handoff and subagent carriers. Only the model's answers, the tools and the words are made up. It starts no
// server, reads no Pi's data and asks no model. How to run it is in make.sh.
import { copyFile, mkdir, rm } from "node:fs/promises";
import { join } from "node:path";
import { constant, obj, str } from "@earendil-works/chord";
import { BACKGROUND_CONTEXT as ctx } from "@earendil-works/chord/context";
import { createModels } from "@earendil-works/pi-ai/models";
import { fauxAssistantMessage, fauxProvider, fauxText, fauxThinking, fauxToolCall } from "@earendil-works/pi-ai/providers/faux";
import { CodemodeSandbox } from "@earendil-works/pi-codemode";
import {
	createRegistry, defineExtension, defineTool, GenerationTask, Harness, hook, section, ToolTask,
} from "@earendil-works/pi-durable";
import { createCodemodeExtension } from "@earendil-works/pi-durable/codemode";
import { StoreStorage } from "@earendil-works/pi-durable/storage/store";
import { inputDraft } from "@earendil-works/pi-roam/v1/harness";
import { handoffTool } from "roam-plugins/context/handoff.ts";
import { whereText } from "roam-plugins/harness/agent-tools.ts";
import { SENDERS } from "roam-plugins/harness/senders.ts";
import { chatDigest, markHeard, writeChat } from "roam-plugins/sessions/chat.ts";
import { placeRequestDelivery } from "roam-plugins/sessions/request-delivery.ts";
import { Anchor, carrier, messageDraft, requestOf } from "roam-plugins/subagents/tasks.ts";
import { openPrivateStore } from "roam-dist/src/files.js";

const PIXEL = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==";
const PROVIDER = "01a2a100-0000-7000-8000-00000000000a";
const ada = { kind: "person", person: "01a2a100-0000-7000-8000-0000000000ad", name: "Ada" } as any;
const ben = { kind: "person", person: "01a2a100-0000-7000-8000-0000000000be", name: "Ben" } as any;
// The root, a project in it, and the session: what the server answers a session that asks where it is.
const WHERE = {
	kind: "ready",
	path: [
		{ kind: "pi.things.pi", workspace: "01a2a100-0000-7000-8000-000000000000" },
		{ kind: "pi.coding.project", workspace: "01a2a100-0000-7000-8000-0000000000b0" },
		{ kind: "pi.sessions.session", workspace: "01a2a100-0000-7000-8000-0000000000c0" },
	],
} as any;
const MAIN = { kind: "conversation", conversation: "1", name: "main", main: true } as any;

type Say = Parameters<typeof fauxAssistantMessage>;

async function open(dir: string, options: { slow?: boolean } = {}) {
	await mkdir(dir, { recursive: true });
	// A clock of its own: a second a reading, so times are in order and a rerun gives the same shape.
	let clock = Date.parse("2026-12-07T10:00:00.000Z");
	const now = () => (clock += 1000);
	const store = await openPrivateStore(join(dir, "store.sqlite"), ctx);
	const storage = await StoreStorage.open(store, "pi.harness.durable", ctx);
	const faux = fauxProvider({
		provider: PROVIDER, api: "faux", models: [{ id: "faux-large", contextWindow: 200_000, cost: { input: 3, output: 15, cacheRead: 0.3, cacheWrite: 3.75 } }],
		...(options.slow ? { tokensPerSecond: 20 } : {}),
	});
	const models = createModels();
	models.setProvider(faux.provider);
	const registry = createRegistry();
	let place = "/work/greenhouse";
	const names = new Map<string, string>();
	const sources = {
		settings: constant({ known: true, ended: false, main: "1", model: null, location: null, conversations: { get: (key: string) => (names.has(key) ? { name: names.get(key) } : undefined) } }),
		harness: constant({ ready: async () => {} }),
		given: constant(undefined),
	} as any;
	const Carrier = carrier(sources);
	const read = defineTool({
		name: "read", description: "Read a file.", parameters: obj({ path: str() }), replay: "safe",
		subject: ({ path }: any) => ({ path }),
		execute: async ({ path }: any) => {
			if (path === "lost.md") return { isError: true, output: [{ type: "text", text: "lost.md: no such file" }] };
			if (path === "leaf.png") return { output: [{ type: "text", text: "leaf.png" }, { type: "image", data: PIXEL, mimeType: "image/png" }] };
			return { output: [{ type: "text", text: `${path}: 12 trays` }] };
		},
	});
	const wait = defineTool({
		name: "bash", description: "Run a command.", parameters: obj({ command: str() }),
		execute: (_args: any, api: any, context: any) => {
			api.output("watering tray 1\n");
			return new Promise((_, reject) => context.abortSignal?.addEventListener("abort", () => reject(new Error("aborted"))));
		},
	});
	// The commit of plugins/subagents/tool.ts `spawn`; its registration on the server is left out.
	const spawn = defineTool({
		name: "pi__subagents__tools__spawn", description: "Starts a subagent.", deferred: true, callers: ["tools"],
		parameters: obj({ name: str(), task: str(), context: str() }), structuredOutputSchema: obj({ name: str(), conversation: str() }),
		subject: (_args: any, outcome: any) => ({ conversation: outcome?.details?.conversation ?? "" }),
		execute: async ({ name, task, context: how }: any, api: any, context: any) => {
			const made = await api.commit(async (tx: any) => {
				const { LiveDoc } = await import("@earendil-works/pi-durable");
				const first = (await tx.doc(LiveDoc, api.conversationId)).run?.first;
				const at = how === "fork" ? (await tx.scanEntries({ conversationId: api.conversationId, maxEntryId: first - 1 }, 1)).items[0]?.id : undefined;
				const anchor = await tx.createTask(Anchor, null, { ownership: { kind: "conversation" }, conversationId: api.conversationId, background: true });
				const ownership = { ownership: { kind: "task", taskId: anchor } } as const;
				const child = at === undefined ? await tx.createConversation(ownership) : await tx.forkConversation(api.conversationId, at, ownership);
				names.set(String(child.id), name);
				const input = { to: child.id, name, text: task, author: MAIN, first: true };
				return { conversation: child.id, carrier: await tx.createTask(Carrier, input as any, ownership) };
			}, context);
			const child = await api.conversation(made.conversation, context);
			await child.submit(messageDraft(task, MAIN, requestOf(made.carrier, 1), made.carrier), context);
			const value = { name, conversation: String(made.conversation) };
			return { output: [{ type: "text", text: JSON.stringify(value) }], structuredOutput: value, details: { conversation: value.conversation } };
		},
	});
	registry.install(createCodemodeExtension({ sandbox: new CodemodeSandbox({ memoryLimitBytes: 64 * 1024 * 1024 }), models: false }));
	registry.install(SENDERS);
	registry.install(defineExtension({ name: "pi.subagents.tasks", tasks: [Anchor, Carrier] }));
	let goOn: string | undefined;
	registry.install(defineExtension({
		name: "made-up", tools: [read, wait, spawn, handoffTool() as any],
		sections: [section("where", () => whereText(WHERE, [])), section("machine", () => `Tools run on potting shed, in ${place}.`)],
		hooks: [hook(GenerationTask, { onYield: () => { const said = goOn; goOn = undefined; return said === undefined ? undefined : { kind: "continue", continue: said }; } })],
	}));
	const reports: unknown[] = [];
	const settings = { retry: { maxRetries: 1, baseDelayMs: 1 }, compaction: { keepRecentTokens: 1, backgroundTokens: 0 }, steeringMode: "all", followUpMode: "all" } as const;
	const durable = await Harness.open(storage, { models, registry, now, settings, onReport: (report) => reports.push(report) }, ctx);
	const root = await durable.root(ctx, { agent: { model: { provider: PROVIDER, modelId: "faux-large" }, thinkingLevel: "low" } });
	let request = 0;
	const send = async (draft: object, to = root) => to.submit({ ...draft, requestId: `request-${++request}` } as any, ctx);
	return {
		durable, root, reports, send, now,
		opened: { durable, ready: async () => {}, closing: false } as any,
		answers: (...answers: Say[]) => faux.setResponses(answers.map(([content, more]) => () => fauxAssistantMessage(content, { ...more, timestamp: now() }))),
		ask: async (draft: object, to = root) => (await send(draft, to)).wait(ctx),
		move: (folder: string) => { place = folder; },
		goOnWith: (said: string) => { goOn = said; },
		close: async () => {
			await durable.close(ctx);
			await store.close(ctx);
			if (reports.length > 0) console.error(dir, reports);
		},
	};
}

const call = (name: string, args: object, id: string) => fauxToolCall(name, args as any, { id });
const script = (code: string, id: string) => call("codemode", { code }, id);
const toolUse = { stopReason: "toolUse" } as const;

/** People, another session's agent and plugins write; tools run, also from a script; a run fails and is retried. */
async function turns(dir: string) {
	const s = await open(dir);
	s.answers(
		[[fauxThinking("Start with the list."), fauxText("I'll read the list."), call("read", { path: "seeds.md" }, "c1"), call("read", { path: "leaf.png" }, "c2")], toolUse],
		[[script("const [a] = await Promise.all([tools.read({ path: 'beds.md' })]);\ntry { await tools.read({ path: 'lost.md' }) } catch (error) { text(error.message) }\nreturn a", "c3")], toolUse],
		["Twelve trays of seeds."],
	);
	await s.ask(inputDraft(ada, "How many seed trays are there? See @seeds.md", [
		{ mention: { type: "pi.files.file", subject: { path: "seeds.md" }, label: "seeds.md", at: 36, end: 45, outcome: "expanded" }, content: [{ type: "text", text: '<mention n="1">seeds.md</mention>' }, { type: "image", data: PIXEL, mimeType: "image/png" }] },
	] as any));
	await writeChat(s.opened, s.root, { author: ben, said: "Did the basil come up?", mentions: [], sentAt: s.now() } as any, "chat-1", ctx);
	const chat = (await chatDigest(s.opened, s.root, ctx))!;
	s.answers(["The basil is up."]);
	await s.ask(inputDraft(ada, "And the basil?", [], undefined, chat.digest));
	await markHeard(s.root, chat.upTo, ctx);
	s.answers(["Noted."]);
	await s.ask(inputDraft({ kind: "agent", session: "01a2a100-0000-7000-8000-0000000000c1", name: "Orchard" } as any, "Do you have spare trays?", []));
	s.answers(["The frost warning is noted."]);
	await s.ask(inputDraft({ kind: "plugin", plugin: "acme.weather", name: "Weather" } as any, "Frost tonight", []));
	s.answers(["That bed is free."]);
	await s.ask(inputDraft(ada, '<canvas-send board="b1">bed 3</canvas-send>', [], { kind: "pi.canvas.send", data: { board: "b1", name: "Beds", selection: { kind: "items", items: ["i1"] }, note: null } } as any));
	await placeRequestDelivery(s.opened, { kind: "card", conversation: "1", request: "q1", toolCall: "c9" } as any, () => false, ctx);
	s.answers(["Then I'll use peat."]);
	await placeRequestDelivery(s.opened, { kind: "settled", conversation: "1", request: "q1", status: "resolved", toolCall: "c9", answer: { text: "Peat" } } as any, () => false, ctx);
	await s.durable.waitForIdle(ctx);
	s.goOnWith("Check the lids too.");
	s.answers(["Lids are on."], ["All of them."]);
	await s.ask(inputDraft(ada, "Are the lids on?", []));
	s.answers(["", { stopReason: "error", errorMessage: "overloaded_error: try again" }], ["Back again."]);
	await s.ask(inputDraft(ada, "Still there?", []));
	s.answers(["", { stopReason: "error", errorMessage: "invalid_request_error: too many trays" }]);
	await s.ask(inputDraft(ada, "One more thing", []));
	await s.close();
}

/** The main agent starts a subagent, and one from a fork of itself; their reports come back; a person writes to one. */
async function subagents(dir: string) {
	const s = await open(dir);
	s.answers(["Ready."]);
	await s.ask(inputDraft(ada, "We are counting pots today.", []));
	s.answers(
		[[script("return await tools.pi__subagents__tools__spawn({ name: 'pot counter', task: 'Count the pots.', context: 'fresh' })", "c1")], toolUse],
		["Forty pots."], ["The counter is at work."], ["Forty pots, it says."], ["Forty pots, it says again."],
	);
	await s.ask(inputDraft(ada, "Have someone count the pots.", []));
	await s.durable.waitForIdle(ctx);
	await new Promise((done) => setTimeout(done, 300));
	s.move("/work/greenhouse/north");
	s.answers(
		[[script("return await tools.pi__subagents__tools__spawn({ name: 'second look', task: 'Count them again.', context: 'fork' })", "c2")], toolUse],
		["Forty-one."], ["Asked for a second look."], ["Forty-one now."], ["Forty-one, then."],
	);
	await s.ask(inputDraft(ada, "Check that count.", []));
	await s.durable.waitForIdle(ctx);
	await new Promise((done) => setTimeout(done, 300));
	await s.close();
}

/** The context starts anew: compacted, handed off, reset; and a conversation is forked with no owner. */
async function contexts(dir: string) {
	const s = await open(dir);
	s.answers(["Tomatoes in bed 1."]);
	await s.ask(inputDraft(ada, "What grows in bed 1?", []));
	s.answers(["Beans in bed 2."]);
	const second = await s.ask(inputDraft(ada, "And in bed 2?", []));
	s.answers(["Beds 1 and 2 hold tomatoes and beans."]);
	await s.durable.waitForTask(await s.root.compact(undefined, ctx), ctx);
	await s.root.waitForIdle(ctx);
	s.answers([[call("handoff", { text: "Plan bed 3 next." }, "c1")], toolUse], ["Bed 3 could hold peas."]);
	await s.ask(inputDraft(ada, "Hand this off, then plan bed 3.", []));
	await s.root.reset(undefined, ctx);
	s.answers(["A clean start."]);
	await s.ask(inputDraft(ada, "Start over.", []));
	const fork = await s.root.fork((second as any).answer, { ownership: { kind: "ownerless" } }, ctx);
	s.answers(["Bed 2 could hold leeks instead."]);
	await s.ask(inputDraft(ben, "What if we change bed 2?", []), fork);
	await s.close();
}

/** Stopped answers, and a worker killed while a command runs and a message waits: the files as they lie then. */
async function cutOff(dir: string) {
	const s = await open(`${dir}.live`, { slow: true });
	s.answers(["This answer is stopped long before it could ever come to its end, for it goes on and on about the watering of trays."]);
	const stopped = await s.send(inputDraft(ada, "Tell me about watering.", []));
	await new Promise((done) => setTimeout(done, 700));
	await s.root.abort(ctx);
	await stopped.wait(ctx);
	s.answers([[script("await tools.bash({ command: 'water --tray 1' })", "c1")], toolUse]);
	await s.send(inputDraft(ada, "Water the trays.", []));
	await new Promise((done) => setTimeout(done, 6000));
	await s.send(inputDraft(ada, "And the pots after.", []));
	await new Promise((done) => setTimeout(done, 1500));
	await mkdir(dir, { recursive: true });
	for (const end of ["", "-wal"]) await copyFile(join(`${dir}.live`, `store.sqlite${end}`), join(dir, `store.sqlite${end}`));
	process.exit(0);
}

const out = process.argv[2]!;
await rm(out, { recursive: true, force: true });
await turns(join(out, "turns"));
await subagents(join(out, "subagents"));
await contexts(join(out, "contexts"));
await cutOff(join(out, "cut_off"));
