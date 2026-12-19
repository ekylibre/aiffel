// Données du site, lues à la construction (copies de data/*.yml faites par scripts/prebuild.mjs).
// Seules les versions publiées sont exposées, sans la partie `next`. Repris du site lyvre.org.
import { parse } from "yaml";
import changelogRaw from "../data/changelog.yml?raw";
import featuresRaw from "../data/features.yml?raw";
import comparatifRaw from "../data/comparatif.yml?raw";

export type Kind = "action" | "new" | "improved" | "fixed";
/** Aiffel ne distingue pas de types de structure dans ses nouveautés (gardé pour les composants de Lyvre). */
export type Structure = string;

export interface Entry {
  kind: Kind;
  structure?: Structure;
  text: string;
}
export interface Version {
  version: string;
  date: string;
  title: string;
  entries: Entry[];
}
export interface Feature {
  id: string;
  domain: string;
  title: string;
  text: string;
  since?: string;
  status?: "available" | "soon";
}
export interface Domain {
  id: string;
  emoji: string;
  title: string;
  intro?: string;
}
export interface Audience {
  id: string;
  emoji: string;
  title: string;
  points: string[];
}
export interface Highlight {
  emoji: string;
  title: string;
  text: string;
}
export interface Integration {
  name: string;
  usage: string;
  state: string;
}
export interface Comparatif {
  releve: string;
  columns: string[];
  rows: { criterion: string; values: string[] }[];
}

export const STRUCTURES: Record<string, string> = {};
export const KINDS: Record<Kind, string> = {
  action: "Action requise",
  new: "Nouveautés",
  improved: "Améliorations",
  fixed: "Corrections",
};

const VERSION = /^\d{4}\.\d{2}\.\d+$/;
const KIND_LIST = Object.keys(KINDS);

function readVersions(): Version[] {
  const data = parse(changelogRaw, { version: "1.1" }) as { versions?: Record<string, unknown>[] };
  return (data.versions ?? []).map((v) => {
    const version = String(v.version);
    if (!VERSION.test(version)) throw new Error(`changelog.yml : version « ${version} » invalide`);
    const entries = ((v.entries as Record<string, unknown>[] | undefined) ?? []).map((e) => {
      if (!KIND_LIST.includes(String(e.kind))) throw new Error(`changelog.yml : kind « ${e.kind} » invalide (${version})`);
      return { kind: e.kind as Kind, text: String(e.text ?? "").trim() };
    });
    return { version, date: isoDate(v.date), title: String(v.title ?? ""), entries };
  });
}

function isoDate(value: unknown): string {
  if (value instanceof Date) return value.toISOString().slice(0, 10);
  return String(value);
}

export const versions: Version[] = readVersions();
export const current = versions[0] ?? { version: "0.0.0", date: "", title: "", entries: [] };

const features = parse(featuresRaw) as {
  highlights: Highlight[];
  audiences: Audience[];
  domains: Domain[];
  features: Feature[];
  integrations: Integration[];
};
export const highlights = features.highlights;
export const audiences = features.audiences;
export const domains = features.domains;
export const featureList = features.features;
export const integrations = features.integrations;
for (const f of featureList) {
  if (!domains.some((d) => d.id === f.domain)) throw new Error(`features.yml : module inconnu pour ${f.id} (${f.domain})`);
  if (f.since && !versions.some((v) => v.version === f.since)) throw new Error(`features.yml : version inconnue pour ${f.id} (${f.since})`);
}

export const comparatif = parse(comparatifRaw) as Comparatif;
for (const r of comparatif.rows) {
  if (r.values.length !== comparatif.columns.length) throw new Error(`comparatif.yml : « ${r.criterion} » n'a pas une valeur par colonne`);
}

export function featuresOf(domain: string): Feature[] {
  return featureList.filter((f) => f.domain === domain);
}

export function formatDate(iso: string): string {
  const d = new Date(`${iso}T12:00:00Z`);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleDateString("fr-FR", { day: "numeric", month: "long", year: "numeric" });
}

export function byKind(entries: Entry[]): [Kind, Entry[]][] {
  return (Object.keys(KINDS) as Kind[])
    .map((k) => [k, entries.filter((e) => e.kind === k)] as [Kind, Entry[]])
    .filter(([, list]) => list.length > 0);
}

/** « Sujet — ce qui change » : le sujet en tête, mis en valeur par la page. */
export function splitEntry(text: string): { where?: string; what: string } {
  const i = text.indexOf(" — ");
  return i > 0 && i < 120 ? { where: text.slice(0, i), what: text.slice(i + 3) } : { what: text };
}

const escapes: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" };

/** Markdown en ligne des textes (gras, code), échappé : à passer à set:html. */
export function inline(text: string): string {
  return text
    .replace(/[&<>"]/g, (c) => escapes[c]!)
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`(.+?)`/g, "<code>$1</code>");
}

export function plain(text: string): string {
  return text.replace(/\*\*(.+?)\*\*/g, "$1").replace(/`(.+?)`/g, "$1");
}
