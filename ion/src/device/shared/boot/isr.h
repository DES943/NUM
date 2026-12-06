#ifndef ION_DEVICE_BOOT_ISR_H
#define ION_DEVICE_BOOT_ISR_H

#ifdef __cplusplus
extern "C" {
#endif

void start();
void abort();
void isr_systick();
void recovery_start();

void svcall_handler();
/* NUM Link : défini dans ion/src/device/shared/usb/link.cpp ; faible pour
 * les cibles qui ne lient pas la liaison (l'interruption n'y est jamais
 * activée) */
void isr_usb_otg_fs() __attribute__((weak));

#ifdef __cplusplus
}
#endif

#endif
