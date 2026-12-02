#
# ------------------------------------------------------------
# Copyright (c) All rights reserved
# SiLab, Institute of Physics, University of Bonn
# ------------------------------------------------------------
#

from tjmonopix2.analysis import analysis, plotting
from tjmonopix2.scans.shift_and_inject import (get_scan_loop_mask_steps,
                                               shift_and_inject)
from tjmonopix2.system.scan_base import ScanBase
from tqdm import tqdm
from PIL import Image

import yaml, json, argparse
import numpy as np


class AnalogScan(ScanBase):
    scan_id = 'analog_scan'
    is_parallel_scan = True  # Inject all chips at once using the broadcast chip ID
    imagen_path = "/home/pixlab/Downloads/fotoific.jpg"
    n_bits = 6
        

    def _configure(self, start_column=0, stop_column=512, start_row=0, stop_row=512, ruta_mask="output_data/module_0/chip_0/masked_pixels.yaml", col_bad=[], bcid_enabled=True, **_):
        self.chip.masks['enable'][start_column:stop_column, start_row:stop_row] = True
        self.chip.masks['injection'][start_column:stop_column, start_row:stop_row] = True
        #self.chip.masks['tdac'][start_column:stop_column, start_row:stop_row] = 0b100
        # self.chip.masks['hitor'][0, 0] = True

        # # Read masked pixels from masked_pixels.yaml
        with open(ruta_mask) as f:
            masked_pixels = yaml.full_load(f)

        for i in range(0, len(masked_pixels['masked_pixels'])):
            row = masked_pixels['masked_pixels'][i]['row']
            col = masked_pixels['masked_pixels'][i]['col']
            self.chip.masks.disable_mask[col, row] = False
           # self.chip.masks['tdac'][col, row] = 0 # --> Max solution to disable the pixel BUT not store in use_pixel NOR in masks.enable


        #col_bad = []
        # W03R17
        #col_bad += [224]
        # W05R24
        #col_bad += [44]
        #col_bad += [45]
        #col_bad += [118]
        #col_bad += [119]
        #col_bad += [239]
        #col_bad += [240]
        # col_bad += list(range(448,512)) # HV col disabled
        # Disable readout for double-columns of col_disabled and those outside start_column:stop_column
        col_disabled = col_bad
        col_disabled += list(range(0, start_column & 0xfffe))
        col_disabled += list(range((stop_column + 1) & 0xfffe, 512))
        reg_values = [0xffff] * 16
        for col in col_disabled:
            dcol = col // 2
            reg_values[dcol//16] &= ~(1 << (dcol % 16))
        # print(" ".join(f"{x:016b}" for x in reg_values))
        for i, v in enumerate(reg_values):
            #print(f"test i {enumerate(reg_values)}")
            # EN_RO_CONFsource /home/labb2/tj-monopix2-daq-development/venv/bin/activate
            self.chip._write_register(155+i, v)
            # EN_BCID_CONF (to disable BCID distribution on cols under test, use 0 instead of v, doing this the TOT is 0 since Le and trailing edge are not assigned BCID is missing)
            # To enable it all the matrix (higher I_LV and Temp), use  self.chip._write_register(171+i, 0xffff)
            # To enable only the used columns, use  self.chip._write_register(171+i, v)
            # To disable BCID distribution in all columns, use  self.chip._write_register(171+i, 0)
            if bcid_enabled:
                self.chip._write_register(171+i, v)
            else:
                self.chip._write_register(171+i, 0)
            # EN_RO_RST_CONF
            self.chip._write_register(187+i, v)
            # EN_FREEZE_CONF
            self.chip._write_register(203+i, v)
            # Read back
            # print(f"{i:3d} {v:016b} {self.chip._get_register_value(155+i):016b} {self.chip._get_register_value(171+i):016b} {self.chip._get_register_value(187+i):016b} {self.chip._get_register_value(203+i):016b}")



        self.chip.masks.apply_disable_mask()
        
        self.chip._base_enable = self.chip.masks['enable'].copy()
        if not hasattr(self, '_configured_chips'):
            self._configured_chips = []
        if self.chip not in self._configured_chips:
            self._configured_chips.append(self.chip)
        n_cols = stop_column - start_column
        n_rows = stop_row - start_row
        img = Image.open(self.imagen_path).convert('L').resize((n_cols, n_rows))
        img_array = np.array(img).T  

        levels = np.zeros((512, 512), dtype=np.uint8)
        levels[start_column:stop_column, start_row:stop_row] = (img_array >> (8 - self.n_bits)).astype(np.uint8)
        self.image_levels = levels

        self.chip.masks.update(force=True)

        #self.chip.registers["IBIAS"].write(100) #W15=100 W5=250
        #self.chip.registers["ITHR"].write(50)  # W15=50 W5=0
        #self.chip.registers["ICASN"].write(0)  # W15=0 W5=120
        # self.chip.registers["IDB"].write(100)  
        #self.chip.registers["ITUNE"].write(50)
        # self.chip.registers["IDEL"].write(88)  
        # self.chip.registers["IRAM"].write(50)
        # self.chip.registers["VRESET"].write(143) 
        # self.chip.registers["VCASP"].write(93)
        # self.chip.registers["VCASC"].write(205)
        # self.chip.registers["VCLIP"].write(255)

        # # # configuration to monitor ITUNE
        # self.chip.registers["MON_EN_ITUNE"].write(1)
        # self.chip.registers["OVR_EN_ITUNE"].write(0)

        # # configuration to overwrite ITUNE
        # self.chip.registers["MON_EN_ITUNE"].write(0)
        # self.chip.registers["OVR_EN_ITUNE"].write(1) # 1 se voglio abilitare OVRITUNE
        self.chip.registers["VL"].write(30)
        self.chip.registers["VH"].write(150)
        self.chip.registers["SEL_PULSE_EXT_CONF"].write(0)

    def _scan(self, n_injections=100, **_):
        masks = ['injection'] if self.is_parallel_scan else ['injection', 'enable']
        n_bits = self.n_bits
        base_inj = max(1, n_injections // (2**n_bits - 1))  

        with self.readout(scan_param_id=0):
            for bit in range(n_bits):
                inj_this_pass = base_inj * (2 ** bit)
                bit_mask = ((self.image_levels >> bit) & 1).astype(bool)

                for c in self._configured_chips:
                    c.masks['enable'][:] = c._base_enable & bit_mask
                    c.masks.update(force=True)

                with self.broadcast() as chip:
                    pbar = tqdm(total=get_scan_loop_mask_steps(chip), unit=f'Bit {bit} ({inj_this_pass} inj)')
                    shift_and_inject(chip=chip, n_injections=inj_this_pass, pbar=pbar, scan_param_id=0, masks=masks)
                    pbar.close()

        self.log.success('Scan finished')

    def _analyze(self):
        with analysis.Analysis(raw_data_file=self.output_filename + '.h5', **self.configuration['bench']['analysis']) as a:
            a.analyze_data()

        if self.configuration['bench']['analysis']['create_pdf']:
            with plotting.Plotting(analyzed_data_file=a.analyzed_data_file) as p:
                p.create_standard_plots()


if __name__ == "__main__":
    config_path = "scan_config.yaml"
    with open(config_path) as f:
        config_data = yaml.full_load(f)
    scan_configuration = config_data.get("scan_configuration")
    scan_configuration_per_chip = config_data.get("scan_configuration_per_chip")
    with AnalogScan(scan_config=scan_configuration,scan_config_per_chip=scan_configuration_per_chip) as scan:
        scan.start()
