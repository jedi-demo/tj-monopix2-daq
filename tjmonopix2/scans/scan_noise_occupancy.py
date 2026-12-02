#
# ------------------------------------------------------------
# Copyright (c) All rights reserved
# SiLab, Institute of Physics, University of Bonn
# ------------------------------------------------------------
#

import time
import threading
import numpy as np
import tables as tb
from tqdm import tqdm
import yaml

from tjmonopix2.analysis import analysis, plotting
from tjmonopix2.system.scan_base import ScanBase


class NoiseOccScan(ScanBase):
    scan_id = 'noise_occupancy_scan'
    is_parallel_scan = True
    stop_scan = threading.Event()

    def _configure(self, start_column=0, stop_column=512, start_row=0, stop_row=512, ruta_mask="output_data/module_0/chip_0/masked_pixels.yaml", col_bad=[], bcid_enabled=True, **_):
        self.chip.masks['enable'][start_column:stop_column, start_row:stop_row] = True
        self.chip.masks['injection'][:, :] = False
        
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
        self.chip.masks.update(force=True)

    def _scan(self, start_column=0, stop_column=400, start_row=0, stop_row=192, scan_timeout=2, min_occupancy=1, **_):
        '''
        Noise occupancy scan main loop

        Parameters
        ----------
        scan_timeout : int
            Time of data taking
        min_occupancy : int
            Maximum allowed hits for a pixel to not be classified noisy
        '''

        def timed_out():
            if scan_timeout:
                current_time = time.time()
                if current_time - start_time > scan_timeout:
                    return True
            return False

        self.data.n_pixels = (stop_column - start_column) * (stop_row - start_row)
        self.data.min_occupancy = min_occupancy

        self.pbar = tqdm(total=scan_timeout, unit='')
        start_time = time.time()

        with self.readout():
            self.stop_scan.clear()
            while not (self.stop_scan.is_set() or timed_out()):
                # Update progress bar
                time.sleep(1)
                self.pbar.update(1)

        self.pbar.close()
        self.log.success('Scan finished')

    def _analyze(self):
        min_occupancy = self.configuration['scan']['min_occupancy']
        with analysis.Analysis(raw_data_file=self.output_filename + '.h5', **self.configuration['bench']['analysis']) as a:
            a.analyze_data()
            with tb.open_file(a.analyzed_data_file) as in_file:
                occupancy = in_file.root.HistOcc[:].sum(axis=2)
                disable_mask = ~(occupancy > min_occupancy)  # Mask everything larger than min. occupancy
            n_disabled_pixels = np.count_nonzero(np.concatenate(np.invert(disable_mask)))
            self.chip.masks.disable_mask &= disable_mask
            self.chip.masks.apply_disable_mask()

        self.log.success('Found and disabled {0} noisy pixels.'.format(n_disabled_pixels))
        disabled_coords = np.argwhere(~self.chip.masks.disable_mask)
        masked_list = [{'col': int(col), 'row': int(row)} for col, row in disabled_coords]
        
        mask_filepath = f"output_data/module_8/chip_0/noisy_pixels_{self.chip.chip_sn}.yaml"
        with open(mask_filepath, 'w') as f:
            yaml.dump({'masked_pixels': masked_list}, f)
        self.log.info(f"Noisy pixel mask saved in {mask_filepath}")
        if self.configuration['bench']['analysis']['create_pdf']:
            with plotting.Plotting(analyzed_data_file=a.analyzed_data_file) as p:
                p.create_standard_plots()


if __name__ == "__main__":
    config_path = "scan_config.yaml"
    with open(config_path) as f:
        config_data = yaml.full_load(f)
    scan_configuration = config_data.get("scan_configuration")
    scan_configuration_per_chip = config_data.get("scan_configuration_per_chip")
    with NoiseOccScan(scan_config=scan_configuration, scan_config_per_chip=scan_configuration_per_chip) as scan:
        scan.start()
