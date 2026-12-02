#
# ------------------------------------------------------------
# Copyright (c) All rights reserved
# SiLab, Institute of Physics, University of Bonn
# ------------------------------------------------------------
#

import time
import threading
from tqdm import tqdm
import yaml

from tjmonopix2.analysis import analysis, plotting
from tjmonopix2.system.scan_base import ScanBase


class SourceScan(ScanBase):
    scan_id = 'source_scan'
    is_parallel_scan = True

    stop_scan = threading.Event()

    def _configure(self, start_column=0, stop_column=512, start_row=0, stop_row=512, ruta_mask="output_data/module_0/chip_0/masked_pixels.yaml", col_bad=[], bcid_enabled=True, **_):
        self.chip.masks['enable'][start_column:stop_column, start_row:stop_row] = True
        with open(ruta_mask) as f:
            masked_pixels = yaml.full_load(f)

        for i in range(0, len(masked_pixels['masked_pixels'])):
            row = masked_pixels['masked_pixels'][i]['row']
            col = masked_pixels['masked_pixels'][i]['col']
            self.chip.masks.disable_mask[col, row] = False
           # self.chip.masks['tdac'][col, row] = 0 # --> Max solution to disable the pixel BUT not store in use_pixel NOR in masks.enable


        #col_bad = []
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
        self.log.info("Configured.")

    def _scan(self, scan_timeout=10, **_):
        def timed_out():
            if scan_timeout:
                current_time = time.time()
                if current_time - start_time > scan_timeout:
                    self.log.info('Scan timeout was reached')
                    return True
            return False

        self.pbar = tqdm(total=scan_timeout, unit='')  # [s]
        start_time = time.time()
        with self.broadcast() as chip:
            chip._write_register(146, 0b100)   # WR_BCID_CNT_RST = 1
            chip._write_register(146, 0b000)
        with self.readout():
            self.stop_scan.clear()

            while not (self.stop_scan.is_set() or timed_out()):
                try:
                    time.sleep(1)

                    # Update progress bar
                    try:
                        self.pbar.update(1)
                    except ValueError:
                        pass

                except KeyboardInterrupt:  # React on keyboard interupt
                    self.stop_scan.set()
                    self.log.info('Scan was stopped due to keyboard interrupt')

        self.pbar.close()
        self.log.success('Scan finished')

    def _analyze(self):
        tot_calib_file = self.configuration['scan'].get('tot_calib_file', None)
        if tot_calib_file is not None:
            self.configuration['bench']['analysis']['cluster_hits'] = True

        with analysis.Analysis(raw_data_file=self.output_filename + '.h5', tot_calib_file=tot_calib_file, **self.configuration['bench']['analysis']) as a:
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
    with SourceScan(scan_config=scan_configuration,scan_config_per_chip=scan_configuration_per_chip) as scan:
        scan.start()
