import Lean.Data.Json
import Tessera.Model

namespace Tessera

open Lean (Json)

/-- The canonical object type produced by `Json.getObj?`. -/
abbrev JsonObj := Std.TreeMap.Raw String Json compare

def field? (obj : JsonObj) (key : String) : Except String Json :=
  match obj.get? key with
  | some value => pure value
  | none => throw s!"missing field {key}"

def keysOf (obj : JsonObj) : List String :=
  obj.foldl (fun acc key _ => key :: acc) []

def jsonString? (j : Json) : Except String String :=
  match j with
  | .str s => pure s
  | _ => throw "expected a string"

def jsonInt? (j : Json) : Except String Int :=
  match j with
  | .num n =>
      if n.exponent = 0 then pure n.mantissa else throw "expected an integer"
  | _ => throw "expected an integer"

def jsonNat? (j : Json) : Except String Nat := do
  let n ← jsonInt? j
  if n < 0 then throw "expected a natural number" else pure n.toNat

def jsonBool? (j : Json) : Except String Bool :=
  match j with
  | .bool b => pure b
  | _ => throw "expected a boolean"

def strField (obj : JsonObj) (key : String) : Except String String := do
  jsonString? (← field? obj key)

def intField (obj : JsonObj) (key : String) : Except String Int := do
  jsonInt? (← field? obj key)

def natField (obj : JsonObj) (key : String) : Except String Nat := do
  jsonNat? (← field? obj key)

def boolField (obj : JsonObj) (key : String) : Except String Bool := do
  jsonBool? (← field? obj key)

def decisionOf (s : String) : Except String Decision :=
  match s with
  | "commit" => pure .commit
  | "abort" => pure .abort
  | _ => throw s!"unknown decision {s}"

def fieldsFor (action : String) : Option (List String) :=
  match action with
  | "begin" => some ["txn", "ts"]
  | "read" => some ["txn", "cell", "key"]
  | "read_ok" => some ["txn", "cell", "key", "value"]
  | "write" => some ["txn", "cell", "key"]
  | "prepare" => some ["txn", "cell", "pts"]
  | "vote" => some ["txn", "cell", "yes"]
  | "decide" => some ["txn", "decision", "cts"]
  | "apply" => some ["txn", "cell"]
  | "abort" => some ["txn", "cell"]
  | "acquire" => some ["owner", "ok"]
  | "release" => some ["owner"]
  | "park" => some ["txn", "reason"]
  | "wake" => some ["txn"]
  | "recover" => some []
  | "crash" => some []
  | _ => none

def actionOf (name : String) (obj : JsonObj) : Except String Action :=
  match name with
  | "begin" => do
      let txn ← strField obj "txn"
      let ts ← intField obj "ts"
      pure (.begin txn ts)
  | "read" => do
      let txn ← strField obj "txn"
      let cell ← strField obj "cell"
      let key ← strField obj "key"
      pure (.read txn cell key)
  | "read_ok" => do
      let txn ← strField obj "txn"
      let cell ← strField obj "cell"
      let key ← strField obj "key"
      let value ← strField obj "value"
      pure (.readOk txn cell key value)
  | "write" => do
      let txn ← strField obj "txn"
      let cell ← strField obj "cell"
      let key ← strField obj "key"
      pure (.write txn cell key)
  | "prepare" => do
      let txn ← strField obj "txn"
      let cell ← strField obj "cell"
      let pts ← intField obj "pts"
      pure (.prepare txn cell pts)
  | "vote" => do
      let txn ← strField obj "txn"
      let cell ← strField obj "cell"
      let yes ← boolField obj "yes"
      pure (.vote txn cell yes)
  | "decide" => do
      let txn ← strField obj "txn"
      let decision ← decisionOf (← strField obj "decision")
      let cts ← intField obj "cts"
      pure (.decide txn decision cts)
  | "apply" => do
      let txn ← strField obj "txn"
      let cell ← strField obj "cell"
      pure (.apply txn cell)
  | "abort" => do
      let txn ← strField obj "txn"
      let cell ← strField obj "cell"
      pure (.abort txn cell)
  | "acquire" => do
      let owner ← strField obj "owner"
      let ok ← boolField obj "ok"
      pure (.acquire owner ok)
  | "release" => do
      let owner ← strField obj "owner"
      pure (.release owner)
  | "park" => do
      let txn ← strField obj "txn"
      let reason ← strField obj "reason"
      pure (.park txn reason)
  | "wake" => do
      let txn ← strField obj "txn"
      pure (.wake txn)
  | "recover" => pure .recover
  | "crash" => pure .crash
  | _ => throw s!"unknown action {name}"

def stripOneNewline (s : String) : String :=
  match s.toList.reverse with
  | '\n' :: rest => String.ofList rest.reverse
  | _ => s

def decodeLine (line : String) : Except String Event := do
  let text := stripOneNewline line
  if text.toList.any (fun c => c == '\n' || c == '\r') then
    throw "a trace line may carry exactly one trailing newline"
  let j ← Json.parse text
  let obj ← j.getObj?
  let actionName ← strField obj "action"
  let fields ← match fieldsFor actionName with
    | some fields => pure fields
    | none => throw s!"unknown action {actionName}"
  let allowed := "seq" :: "epoch" :: "action" :: fields
  let extras := (keysOf obj).filter (fun key => !allowed.any (fun a => a == key))
  if !extras.isEmpty then
    throw s!"unexpected fields {extras} for {actionName}"
  let seq ← natField obj "seq"
  let epoch ← natField obj "epoch"
  if seq = 0 then throw "seq must be a positive integer"
  let action ← actionOf actionName obj
  pure { seq := seq, epoch := epoch, action := action }

def dropTrailingEmpty (lines : List String) : List String :=
  match lines.reverse with
  | "" :: rest => rest.reverse
  | _ => lines

def decodeLinesAux : Nat → List String → Except String (List Event)
  | _, [] => pure []
  | n, line :: rest => do
      let e ← decodeLine line
      if e.seq = n then
        let es ← decodeLinesAux (n + 1) rest
        pure (e :: es)
      else
        throw s!"non-contiguous seq: expected {n}, got {e.seq}"

def decodeTrace (text : String) : Except String (List Event) :=
  decodeLinesAux 1 (dropTrailingEmpty (text.splitOn "\n"))

end Tessera
