import Tessera.Decode

open Tessera

def main (args : List String) : IO UInt32 := do
  match args with
  | [path] =>
      try
        let text ← IO.FS.readFile path
        match decodeTrace text with
        | .error _ =>
            IO.println "reject"
            pure 1
        | .ok trace =>
            if check trace then
              IO.println "accept"
              pure 0
            else
              IO.println "reject"
              pure 1
      catch _ =>
        IO.println "reject"
        pure 1
  | _ =>
      IO.eprintln "usage: tessera-check <path>"
      pure 2
