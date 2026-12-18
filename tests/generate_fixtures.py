#!/usr/bin/env python3
"""
Generate minimal, ERC-clean KiCad 10 test projects (2-layer and 6-layer in a subdirectory)
for automated KiBot integration tests in CI.

Each board has:
  - R1 (SMD 0603, LCSC=C25804)
  - J1 (THT 1x02 header, LCSC=C492401)
  - Closed Edge.Cuts outline + valid drill hole so KiCad 10 ERC/Gerber/Drill/BOM/CPL all succeed.
"""

import os
import sys


def make_schematic(project_name):
    return f"""(kicad_sch
\t(version 20260306)
\t(generator "eeschema")
\t(generator_version "10.0")
\t(uuid "11111111-1111-4111-8111-111111111111")
\t(paper "A4")
\t(lib_symbols
\t\t(symbol "Device:R"
\t\t\t(pin_numbers (hide yes))
\t\t\t(pin_names (offset 0))
\t\t\t(exclude_from_sim no)
\t\t\t(in_bom yes)
\t\t\t(on_board yes)
\t\t\t(property "Reference" "R" (at 2.032 0 90) (effects (font (size 1.27 1.27))))
\t\t\t(property "Value" "R" (at 0 0 90) (effects (font (size 1.27 1.27))))
\t\t\t(property "Footprint" "" (at -1.778 0 90) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t\t(property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t\t(symbol "R_0_1"
\t\t\t\t(rectangle (start -1.016 -2.54) (end 1.016 2.54) (stroke (width 0.254) (type default)) (fill (type none)))
\t\t\t)
\t\t\t(symbol "R_1_1"
\t\t\t\t(pin passive line (at 0 3.81 270) (length 1.27) (name "~" (effects (font (size 1.27 1.27)))) (number "1" (effects (font (size 1.27 1.27)))))
\t\t\t\t(pin passive line (at 0 -3.81 90) (length 1.27) (name "~" (effects (font (size 1.27 1.27)))) (number "2" (effects (font (size 1.27 1.27)))))
\t\t\t)
\t\t)
\t\t(symbol "Connector:Conn_01x02"
\t\t\t(exclude_from_sim no)
\t\t\t(in_bom yes)
\t\t\t(on_board yes)
\t\t\t(property "Reference" "J" (at 0 5.08 0) (effects (font (size 1.27 1.27))))
\t\t\t(property "Value" "Conn_01x02" (at 0 -5.08 0) (effects (font (size 1.27 1.27))))
\t\t\t(property "Footprint" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t\t(property "Datasheet" "~" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t\t(symbol "Conn_01x02_1_1"
\t\t\t\t(pin passive line (at -5.08 2.54 0) (length 2.54) (name "Pin_1" (effects (font (size 1.27 1.27)))) (number "1" (effects (font (size 1.27 1.27)))))
\t\t\t\t(pin passive line (at -5.08 -2.54 0) (length 2.54) (name "Pin_2" (effects (font (size 1.27 1.27)))) (number "2" (effects (font (size 1.27 1.27)))))
\t\t\t)
\t\t)
\t)
\t(wire (pts (xy 100 96.19) (xy 114.92 96.19)) (stroke (width 0) (type default)) (uuid "22222222-2222-4222-8222-222222222221"))
\t(wire (pts (xy 114.92 96.19) (xy 114.92 97.46)) (stroke (width 0) (type default)) (uuid "22222222-2222-4222-8222-222222222222"))
\t(wire (pts (xy 100 103.81) (xy 114.92 103.81)) (stroke (width 0) (type default)) (uuid "22222222-2222-4222-8222-222222222223"))
\t(wire (pts (xy 114.92 103.81) (xy 114.92 102.54)) (stroke (width 0) (type default)) (uuid "22222222-2222-4222-8222-222222222224"))
\t(symbol
\t\t(lib_id "Device:R")
\t\t(at 100 100 0)
\t\t(unit 1)
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(uuid "33333333-3333-4333-8333-333333333331")
\t\t(property "Reference" "R1" (at 102 100 0) (effects (font (size 1.27 1.27))))
\t\t(property "Value" "10k" (at 102 102 0) (effects (font (size 1.27 1.27))))
\t\t(property "Footprint" "Resistor_SMD:R_0603_1608Metric" (at 100 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(property "Datasheet" "~" (at 100 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(property "Manufacturer" "UNI-ROYAL" (at 100 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(property "MPN" "0603WAF1002T5E" (at 100 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(property "LCSC" "C25804" (at 100 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(pin "1" (uuid "33333333-3333-4333-8333-333333333332"))
\t\t(pin "2" (uuid "33333333-3333-4333-8333-333333333333"))
\t\t(instances (project "{project_name}" (path "/11111111-1111-4111-8111-111111111111" (reference "R1") (unit 1))))
\t)
\t(symbol
\t\t(lib_id "Connector:Conn_01x02")
\t\t(at 120 100 0)
\t\t(unit 1)
\t\t(exclude_from_sim no)
\t\t(in_bom yes)
\t\t(on_board yes)
\t\t(dnp no)
\t\t(uuid "44444444-4444-4444-8444-444444444441")
\t\t(property "Reference" "J1" (at 120 94 0) (effects (font (size 1.27 1.27))))
\t\t(property "Value" "HDR_1x02" (at 120 106 0) (effects (font (size 1.27 1.27))))
\t\t(property "Footprint" "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical" (at 120 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(property "Datasheet" "~" (at 120 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(property "Manufacturer" "XFCN" (at 120 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(property "MPN" "PZ254V-11-02P" (at 120 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(property "LCSC" "C492401" (at 120 100 0) (effects (font (size 1.27 1.27)) (hide yes)))
\t\t(pin "1" (uuid "44444444-4444-4444-8444-444444444442"))
\t\t(pin "2" (uuid "44444444-4444-4444-8444-444444444443"))
\t\t(instances (project "{project_name}" (path "/11111111-1111-4111-8111-111111111111" (reference "J1") (unit 1))))
\t)
\t(sheet_instances (path "/" (page "1")))
)
"""


def make_pcb(num_layers):
    if num_layers == 2:
        copper = '\t\t(0 "F.Cu" signal)\n\t\t(2 "B.Cu" signal)'
    elif num_layers == 6:
        copper = (
            '\t\t(0 "F.Cu" signal)\n'
            '\t\t(4 "In1.Cu" signal)\n'
            '\t\t(6 "In2.Cu" signal)\n'
            '\t\t(8 "In3.Cu" signal)\n'
            '\t\t(10 "In4.Cu" signal)\n'
            '\t\t(2 "B.Cu" signal)'
        )
    else:
        raise ValueError(f'Unsupported num_layers: {num_layers}')

    return f"""(kicad_pcb
\t(version 20260206)
\t(generator "pcbnew")
\t(generator_version "10.0")
\t(general (thickness 1.6) (legacy_teardrops no))
\t(paper "A4")
\t(layers
{copper}
\t\t(13 "F.Paste" user)
\t\t(15 "B.Paste" user)
\t\t(5 "F.SilkS" user "F.Silkscreen")
\t\t(7 "B.SilkS" user "B.Silkscreen")
\t\t(1 "F.Mask" user)
\t\t(3 "B.Mask" user)
\t\t(25 "Edge.Cuts" user)
\t\t(31 "F.CrtYd" user "F.Courtyard")
\t\t(29 "B.CrtYd" user "B.Courtyard")
\t\t(35 "F.Fab" user)
\t\t(33 "B.Fab" user)
\t)
\t(setup
\t\t(pad_to_mask_clearance 0)
\t\t(pcbplotparams
\t\t\t(layerselection 0x00000000_00000000_55555555_5755f5ff)
\t\t\t(plot_on_all_layers_selection 0x00000000_00000000_00000000_00000000)
\t\t\t(outputformat 1)
\t\t)
\t)
\t(net 0 "")
\t(net 1 "Net-(J1-Pin_1)")
\t(net 2 "Net-(J1-Pin_2)")
\t(footprint "Resistor_SMD:R_0603_1608Metric"
\t\t(layer "F.Cu")
\t\t(uuid "55555555-5555-4555-8555-555555555551")
\t\t(at 105 105)
\t\t(property "Reference" "R1" (at 0 -1.5 0) (layer "F.SilkS") (uuid "55555555-5555-4555-8555-555555555552") (effects (font (size 1 1) (thickness 0.15))))
\t\t(property "Value" "10k" (at 0 1.5 0) (layer "F.Fab") (uuid "55555555-5555-4555-8555-555555555553") (effects (font (size 1 1) (thickness 0.15))))
\t\t(attr smd)
\t\t(pad "1" smd roundrect (at -0.825 0) (size 0.8 0.95) (layers "F.Cu" "F.Mask" "F.Paste") (roundrect_rratio 0.25) (net 1 "Net-(J1-Pin_1)") (uuid "55555555-5555-4555-8555-555555555554"))
\t\t(pad "2" smd roundrect (at 0.825 0) (size 0.8 0.95) (layers "F.Cu" "F.Mask" "F.Paste") (roundrect_rratio 0.25) (net 2 "Net-(J1-Pin_2)") (uuid "55555555-5555-4555-8555-555555555555"))
\t)
\t(footprint "Connector_PinHeader_2.54mm:PinHeader_1x02_P2.54mm_Vertical"
\t\t(layer "F.Cu")
\t\t(uuid "66666666-6666-4666-8666-666666666661")
\t\t(at 115 105)
\t\t(property "Reference" "J1" (at 0 -2 0) (layer "F.SilkS") (uuid "66666666-6666-4666-8666-666666666662") (effects (font (size 1 1) (thickness 0.15))))
\t\t(property "Value" "HDR_1x02" (at 0 4 0) (layer "F.Fab") (uuid "66666666-6666-4666-8666-666666666663") (effects (font (size 1 1) (thickness 0.15))))
\t\t(attr through_hole)
\t\t(pad "1" thru_hole rect (at 0 0) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask") (net 1 "Net-(J1-Pin_1)") (uuid "66666666-6666-4666-8666-666666666664"))
\t\t(pad "2" thru_hole oval (at 0 2.54) (size 1.7 1.7) (drill 1.0) (layers "*.Cu" "*.Mask") (net 2 "Net-(J1-Pin_2)") (uuid "66666666-6666-4666-8666-666666666665"))
\t)
\t(gr_rect (start 100 100) (end 120 112) (stroke (width 0.1) (type solid)) (fill none) (layer "Edge.Cuts") (uuid "77777777-7777-4777-8777-777777777771"))
)
"""


def write_fixture(base_dir, rel_dir, name, layers):
    target = os.path.join(base_dir, rel_dir)
    os.makedirs(target, exist_ok=True)
    with open(os.path.join(target, f'{name}.kicad_sch'), 'w', encoding='utf-8') as f:
        f.write(make_schematic(name))
    with open(os.path.join(target, f'{name}.kicad_pcb'), 'w', encoding='utf-8') as f:
        f.write(make_pcb(layers))
    with open(os.path.join(target, f'{name}.kicad_pro'), 'w', encoding='utf-8') as f:
        f.write('{}\n')


def main():
    out_dir = sys.argv[1] if len(sys.argv) > 1 else '/tmp/kilaunch_fixtures'
    write_fixture(out_dir, 'two_layer', 'Demo2L', 2)
    write_fixture(out_dir, os.path.join('sub', 'six_layer'), 'Demo6L', 6)
    print(f'Generated KiCad 10 test fixtures in {out_dir}')


if __name__ == '__main__':
    main()
