"""Checks of the product-matching rule on entries copied from the real sources.

Usage: python3 scripts/test_med_products.py
"""
from med_products import classify

CASES = [
    # (text, strength, form), expected product
    (("DOLUTEGRAVIR SODIUM", "50MG", "TABLET, COATED; ORAL"), "dtg50"),
    (("Dolutegravir (sodium) Tablet, Film-coated 50mg", "", ""), "dtg50"),
    (("DOLUTEGRAVIR SODIUM", "EQ 25MG BASE", "TABLET;ORAL"), None),
    (("Dolutegravir (as sodium salt)", "10mg", "dispers tab"), "dtg_ped"),
    (("Dolutegravir (sodium) Tablet, Dispersible 10mg", "", ""), "dtg_ped"),
    (("DOLUTEGRAVIR SODIUM MYLTEGA DT", "10mg", "TABLET, COATED; ORAL"), "dtg_ped"),
    (("DOLUTEGRAVIR SODIUM TIVICAY", "5MG", "TABLET; ORAL"), "dtg_ped"),
    (("DOLUTEGRAVIR SODIUM TIVICAY 10MG", "10MG", "ORAL SOLID ORDINARY FILM- COATED TABLETS"), None),
    (("DOLUTEGRA VIR SODIUM TABLET FOR ORAL SUSPENSION (DISPERSIBLE TABLETS) 10MG", "10 MG", "ORAL SOLID ORDINARY SOLUBLE TABLETS"), "dtg_ped"),
    (("Dolutegravir + Lamivudine + Tenofovir DF - FDC", "50mg+300mg+300mg", "tab"), "tld"),
    (("Dolutegravir  Sodium+ Lamivudine + Tenofovovir Disoproxil Fumarate", "", "Tablets"), "tld"),
    (("DOLUTEGRAVIR+ LAMIVUDINE+ FUMARATE DE TENOFOVIR", "", "Comprimé"), "tld"),
    (("Dolutegravir; Lamivudine; Tenofovir Alafenamide", "50 mg; 300 mg; 25 mg", "Tablet"), None),
    (("DOLUTEGRAVIR; EMTRICITABINE; TENOFOVIR ALAFANAMIDE", "50; 200; 25MG", "TABLET"), None),
    (("Abacavir+Dolutegravir+Lamivudine FDC", "600mg+50mg+300mg", "tab"), None),
    (("CABOTEGRAVIR (AS SODIUM)", "600 MG/3ML", "INJECTABLE; INJECTION"), "cab_la"),
    (("Cabotegravir", "", "Solution for Intramuscular Injection"), "cab_la"),
    (("CABOTEGRAVIR (AS SODIUM)", "30MG", "TABLET, COATED; ORAL"), None),
    (("CABOTEGRAVIR; RILPIVIRINE", "600MG/3ML", "SUSPENSION, EXTENDED RELEASE"), None),
    (("LENACAPAVIR", "463.5MG/1.5ML", "SOLUTION; INJECTION"), "len_inj"),
    (("Lenacapavir Sodium", "300", "Film Coated Tablet"), None),
    (("Bedaquiline.", "100", "Oral tablet"), "bdq"),
    (("Bedaquiline", "20mg", "tab"), None),
    (("Bedaquiline fumarate+Pretomanid", "100", "Tablets"), None),
    (("Delamanid", "", "Film Coated Tablet"), "dlm"),
    (("Delamanid", "25mg", "dispers tab"), None),
    (("Pretomanid Tablet 200 mg", "", ""), "pa"),
    (("Artesunate", "60mg", "powder for inj"), "as_inj"),
    (("Artesunate Powder for solution for injection + Sodium Chloride Solution for injection + Sodium Bicarbonate "
      "Solution for injection  9mg/ml + 50mg/ml+60mg", "", ""), "as_inj"),
    (("Artesunate", "100mg", "suppository"), None),
    (("Artesunate", "50 MG", "TABLET; ORAL"), None),
    (("Artesunate Capsule, Soft, Rectal 100mg", "", ""), None),
    (("Artesunate + Amodiaquine", "", ""), None),
    (("Artesunate+Pyronaridine tetraphosphate", "60mg+180mg", "Tablet."), "pyras"),
]


def main() -> int:
    failures = [(args, want, classify(*args)) for args, want in CASES if classify(*args)[0] != want]
    for args, want, got in failures:
        print(f"FAIL {args}: expected {want}, got {got}")
    # with strict=True an entry that leaves strength or form unstated is refused
    if classify("DOLUTEGRAVIR SODIUM", "EQ 10MG BASE", "TABLET;ORAL", strict=True)[0] is not None:
        failures.append("strict")
        print("FAIL strict mode accepted a 10 mg tablet not described as dispersible")
    print(f"{len(CASES) + 1} checks, {len(failures)} failed")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
