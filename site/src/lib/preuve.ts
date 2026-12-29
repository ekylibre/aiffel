// Preuve anti-robot du formulaire de contact (défi ALTCHA v2, PBKDF2), sans dépendance ni service tiers.
// Le service commun site-contact (dépôt ekylibre-supervision) signe le défi et vérifie la solution.
// Calcul par WebCrypto : moins d'une seconde sur un poste, sans bloquer la page. Module identique sur
// lyvre.org, fourmy.org et aiffel.org.

interface Challenge {
  parameters: { algorithm: string; nonce: string; salt: string; cost: number; keyLength: number; keyPrefix: string };
  signature: string;
}

const MAX_COUNTER = 100_000;

const fromHex = (hex: string) => Uint8Array.from(hex.match(/../g) ?? [], (byte) => parseInt(byte, 16));
const toHex = (bytes: Uint8Array) => Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");

async function solve(challenge: Challenge): Promise<{ counter: number; derivedKey: string } | null> {
  const { algorithm, nonce, salt, cost, keyLength, keyPrefix } = challenge.parameters;
  const hash = algorithm.replace("PBKDF2/", "");
  const start = fromHex(nonce);
  const password = new Uint8Array(start.length + 4);
  password.set(start);
  const view = new DataView(password.buffer);
  const derivation = { name: "PBKDF2", hash, salt: fromHex(salt), iterations: cost };
  for (let counter = 0; counter <= MAX_COUNTER; counter++) {
    view.setUint32(start.length, counter);
    const key = await crypto.subtle.importKey("raw", password, "PBKDF2", false, ["deriveBits"]);
    const derivedKey = toHex(new Uint8Array(await crypto.subtle.deriveBits(derivation, key, keyLength * 8)));
    if (derivedKey.startsWith(keyPrefix)) return { counter, derivedKey };
  }
  return null;
}

/** Valeur du champ `altcha`. Vide si le défi manque ou échoue : le service décide alors s'il refuse l'envoi. */
export async function contactProof(url: string): Promise<string> {
  try {
    const res = await fetch(url, { headers: { accept: "application/json" }, cache: "no-store" });
    if (!res.ok) return "";
    const challenge = (await res.json()) as Challenge;
    const solution = await solve(challenge);
    return solution ? btoa(JSON.stringify({ challenge, solution })) : "";
  } catch {
    return "";
  }
}
