// vkshim (P3R): sustituye libvulkan.so para libnnsdk.so y reenvía las llamadas vk* al driver PanVK que el usuario deja
// en <datos>/gpu_driver/ (libvulkan_panfrost.so + meta.json). Sin ese archivo, o con <datos>/no_custom_driver, usa el
// libvulkan.so del sistema. Generado a partir de las funciones vk* que usa el runtime.
#define _GNU_SOURCE
#include <dlfcn.h>
#include <dirent.h>
#include <errno.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>
#include <android/log.h>

#define N_SYMS 112
#define LOGI(...) __android_log_print(ANDROID_LOG_INFO, "vkshim", __VA_ARGS__)

__attribute__((visibility("hidden"))) void *g_tbl[N_SYMS];
static char g_status[1536] = "vkshim: sin iniciar";
static char g_logpath[700];
__attribute__((visibility("default"))) const char *vkshim_status(void) { return g_status; }

#define STUB(i, name) \
    __attribute__((naked, visibility("default"))) void name(void) { \
        __asm__ volatile("adrp x16, g_tbl + " #i "*8\n" \
                         "ldr  x16, [x16, :lo12:g_tbl + " #i "*8]\n" \
                         "br   x16\n"); \
    }

STUB(0, vkAcquireNextImageKHR)
STUB(1, vkAllocateCommandBuffers)
STUB(2, vkAllocateDescriptorSets)
STUB(3, vkAllocateMemory)
STUB(4, vkBeginCommandBuffer)
STUB(5, vkBindBufferMemory)
STUB(6, vkBindImageMemory)
STUB(7, vkCmdBeginQuery)
STUB(8, vkCmdBeginRenderPass)
STUB(9, vkCmdBindDescriptorSets)
STUB(10, vkCmdBindIndexBuffer)
STUB(11, vkCmdBindPipeline)
STUB(12, vkCmdBindVertexBuffers)
STUB(13, vkCmdBlitImage)
STUB(14, vkCmdClearAttachments)
STUB(15, vkCmdClearColorImage)
STUB(16, vkCmdClearDepthStencilImage)
STUB(17, vkCmdCopyBuffer)
STUB(18, vkCmdCopyBufferToImage)
STUB(19, vkCmdCopyImage)
STUB(20, vkCmdCopyImageToBuffer)
STUB(21, vkCmdCopyQueryPoolResults)
STUB(22, vkCmdDispatch)
STUB(23, vkCmdDispatchIndirect)
STUB(24, vkCmdDraw)
STUB(25, vkCmdDrawIndexed)
STUB(26, vkCmdDrawIndexedIndirect)
STUB(27, vkCmdDrawIndirect)
STUB(28, vkCmdEndQuery)
STUB(29, vkCmdEndRenderPass)
STUB(30, vkCmdFillBuffer)
STUB(31, vkCmdPipelineBarrier)
STUB(32, vkCmdPushConstants)
STUB(33, vkCmdResetQueryPool)
STUB(34, vkCmdResolveImage)
STUB(35, vkCmdSetBlendConstants)
STUB(36, vkCmdSetScissor)
STUB(37, vkCmdSetStencilCompareMask)
STUB(38, vkCmdSetStencilReference)
STUB(39, vkCmdSetStencilWriteMask)
STUB(40, vkCmdSetViewport)
STUB(41, vkCmdWriteTimestamp)
STUB(42, vkCreateAndroidSurfaceKHR)
STUB(43, vkCreateBuffer)
STUB(44, vkCreateBufferView)
STUB(45, vkCreateCommandPool)
STUB(46, vkCreateComputePipelines)
STUB(47, vkCreateDescriptorPool)
STUB(48, vkCreateDescriptorSetLayout)
STUB(49, vkCreateDevice)
STUB(50, vkCreateFence)
STUB(51, vkCreateFramebuffer)
STUB(52, vkCreateGraphicsPipelines)
STUB(53, vkCreateImage)
STUB(54, vkCreateImageView)
STUB(55, vkCreateInstance)
STUB(56, vkCreatePipelineCache)
STUB(57, vkCreatePipelineLayout)
STUB(58, vkCreateQueryPool)
STUB(59, vkCreateRenderPass)
STUB(60, vkCreateSampler)
STUB(61, vkCreateSemaphore)
STUB(62, vkCreateShaderModule)
STUB(63, vkCreateSwapchainKHR)
STUB(64, vkDestroyBuffer)
STUB(65, vkDestroyBufferView)
STUB(66, vkDestroyDescriptorPool)
STUB(67, vkDestroyDescriptorSetLayout)
STUB(68, vkDestroyFramebuffer)
STUB(69, vkDestroyImage)
STUB(70, vkDestroyImageView)
STUB(71, vkDestroyPipeline)
STUB(72, vkDestroyPipelineCache)
STUB(73, vkDestroyPipelineLayout)
STUB(74, vkDestroySampler)
STUB(75, vkDestroyShaderModule)
STUB(76, vkDestroySurfaceKHR)
STUB(77, vkDestroySwapchainKHR)
STUB(78, vkEndCommandBuffer)
STUB(79, vkEnumerateDeviceExtensionProperties)
STUB(80, vkEnumeratePhysicalDevices)
STUB(81, vkFreeMemory)
STUB(82, vkGetBufferMemoryRequirements)
STUB(83, vkGetDeviceProcAddr)
STUB(84, vkGetDeviceQueue)
STUB(85, vkGetFenceStatus)
STUB(86, vkGetImageMemoryRequirements)
STUB(87, vkGetInstanceProcAddr)
STUB(88, vkGetPhysicalDeviceFeatures)
STUB(89, vkGetPhysicalDeviceFeatures2)
STUB(90, vkGetPhysicalDeviceFormatProperties)
STUB(91, vkGetPhysicalDeviceMemoryProperties)
STUB(92, vkGetPhysicalDeviceProperties)
STUB(93, vkGetPhysicalDeviceProperties2)
STUB(94, vkGetPhysicalDeviceQueueFamilyProperties)
STUB(95, vkGetPhysicalDeviceSurfaceCapabilitiesKHR)
STUB(96, vkGetPhysicalDeviceSurfaceFormatsKHR)
STUB(97, vkGetPipelineCacheData)
STUB(98, vkGetQueryPoolResults)
STUB(99, vkGetSwapchainImagesKHR)
STUB(100, vkInvalidateMappedMemoryRanges)
STUB(101, vkMapMemory)
STUB(102, vkMergePipelineCaches)
STUB(103, vkQueuePresentKHR)
STUB(104, vkQueueSubmit)
STUB(105, vkQueueWaitIdle)
STUB(106, vkResetCommandBuffer)
STUB(107, vkResetDescriptorPool)
STUB(108, vkResetFences)
STUB(109, vkUnmapMemory)
STUB(110, vkUpdateDescriptorSets)
STUB(111, vkWaitForFences)

static const char *const k_names[N_SYMS] = {
    "vkAcquireNextImageKHR",
    "vkAllocateCommandBuffers",
    "vkAllocateDescriptorSets",
    "vkAllocateMemory",
    "vkBeginCommandBuffer",
    "vkBindBufferMemory",
    "vkBindImageMemory",
    "vkCmdBeginQuery",
    "vkCmdBeginRenderPass",
    "vkCmdBindDescriptorSets",
    "vkCmdBindIndexBuffer",
    "vkCmdBindPipeline",
    "vkCmdBindVertexBuffers",
    "vkCmdBlitImage",
    "vkCmdClearAttachments",
    "vkCmdClearColorImage",
    "vkCmdClearDepthStencilImage",
    "vkCmdCopyBuffer",
    "vkCmdCopyBufferToImage",
    "vkCmdCopyImage",
    "vkCmdCopyImageToBuffer",
    "vkCmdCopyQueryPoolResults",
    "vkCmdDispatch",
    "vkCmdDispatchIndirect",
    "vkCmdDraw",
    "vkCmdDrawIndexed",
    "vkCmdDrawIndexedIndirect",
    "vkCmdDrawIndirect",
    "vkCmdEndQuery",
    "vkCmdEndRenderPass",
    "vkCmdFillBuffer",
    "vkCmdPipelineBarrier",
    "vkCmdPushConstants",
    "vkCmdResetQueryPool",
    "vkCmdResolveImage",
    "vkCmdSetBlendConstants",
    "vkCmdSetScissor",
    "vkCmdSetStencilCompareMask",
    "vkCmdSetStencilReference",
    "vkCmdSetStencilWriteMask",
    "vkCmdSetViewport",
    "vkCmdWriteTimestamp",
    "vkCreateAndroidSurfaceKHR",
    "vkCreateBuffer",
    "vkCreateBufferView",
    "vkCreateCommandPool",
    "vkCreateComputePipelines",
    "vkCreateDescriptorPool",
    "vkCreateDescriptorSetLayout",
    "vkCreateDevice",
    "vkCreateFence",
    "vkCreateFramebuffer",
    "vkCreateGraphicsPipelines",
    "vkCreateImage",
    "vkCreateImageView",
    "vkCreateInstance",
    "vkCreatePipelineCache",
    "vkCreatePipelineLayout",
    "vkCreateQueryPool",
    "vkCreateRenderPass",
    "vkCreateSampler",
    "vkCreateSemaphore",
    "vkCreateShaderModule",
    "vkCreateSwapchainKHR",
    "vkDestroyBuffer",
    "vkDestroyBufferView",
    "vkDestroyDescriptorPool",
    "vkDestroyDescriptorSetLayout",
    "vkDestroyFramebuffer",
    "vkDestroyImage",
    "vkDestroyImageView",
    "vkDestroyPipeline",
    "vkDestroyPipelineCache",
    "vkDestroyPipelineLayout",
    "vkDestroySampler",
    "vkDestroyShaderModule",
    "vkDestroySurfaceKHR",
    "vkDestroySwapchainKHR",
    "vkEndCommandBuffer",
    "vkEnumerateDeviceExtensionProperties",
    "vkEnumeratePhysicalDevices",
    "vkFreeMemory",
    "vkGetBufferMemoryRequirements",
    "vkGetDeviceProcAddr",
    "vkGetDeviceQueue",
    "vkGetFenceStatus",
    "vkGetImageMemoryRequirements",
    "vkGetInstanceProcAddr",
    "vkGetPhysicalDeviceFeatures",
    "vkGetPhysicalDeviceFeatures2",
    "vkGetPhysicalDeviceFormatProperties",
    "vkGetPhysicalDeviceMemoryProperties",
    "vkGetPhysicalDeviceProperties",
    "vkGetPhysicalDeviceProperties2",
    "vkGetPhysicalDeviceQueueFamilyProperties",
    "vkGetPhysicalDeviceSurfaceCapabilitiesKHR",
    "vkGetPhysicalDeviceSurfaceFormatsKHR",
    "vkGetPipelineCacheData",
    "vkGetQueryPoolResults",
    "vkGetSwapchainImagesKHR",
    "vkInvalidateMappedMemoryRanges",
    "vkMapMemory",
    "vkMergePipelineCaches",
    "vkQueuePresentKHR",
    "vkQueueSubmit",
    "vkQueueWaitIdle",
    "vkResetCommandBuffer",
    "vkResetDescriptorPool",
    "vkResetFences",
    "vkUnmapMemory",
    "vkUpdateDescriptorSets",
    "vkWaitForFences",
};


static void vlog(const char *fmt, ...) {
    if (!g_logpath[0]) return;
    FILE *f = fopen(g_logpath, "a");
    if (!f) return;
    va_list ap;
    va_start(ap, fmt);
    vfprintf(f, fmt, ap);
    va_end(ap);
    fputc('\n', f);
    fclose(f);
}

static void setstatus(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_status, sizeof g_status, fmt, ap);
    va_end(ap);
    vlog("%s", g_status);
}

static void miss_0(void) { LOGI("falta en el driver: %s", k_names[0]); vlog("falta en el driver: %s", k_names[0]); abort(); }
static void miss_1(void) { LOGI("falta en el driver: %s", k_names[1]); vlog("falta en el driver: %s", k_names[1]); abort(); }
static void miss_2(void) { LOGI("falta en el driver: %s", k_names[2]); vlog("falta en el driver: %s", k_names[2]); abort(); }
static void miss_3(void) { LOGI("falta en el driver: %s", k_names[3]); vlog("falta en el driver: %s", k_names[3]); abort(); }
static void miss_4(void) { LOGI("falta en el driver: %s", k_names[4]); vlog("falta en el driver: %s", k_names[4]); abort(); }
static void miss_5(void) { LOGI("falta en el driver: %s", k_names[5]); vlog("falta en el driver: %s", k_names[5]); abort(); }
static void miss_6(void) { LOGI("falta en el driver: %s", k_names[6]); vlog("falta en el driver: %s", k_names[6]); abort(); }
static void miss_7(void) { LOGI("falta en el driver: %s", k_names[7]); vlog("falta en el driver: %s", k_names[7]); abort(); }
static void miss_8(void) { LOGI("falta en el driver: %s", k_names[8]); vlog("falta en el driver: %s", k_names[8]); abort(); }
static void miss_9(void) { LOGI("falta en el driver: %s", k_names[9]); vlog("falta en el driver: %s", k_names[9]); abort(); }
static void miss_10(void) { LOGI("falta en el driver: %s", k_names[10]); vlog("falta en el driver: %s", k_names[10]); abort(); }
static void miss_11(void) { LOGI("falta en el driver: %s", k_names[11]); vlog("falta en el driver: %s", k_names[11]); abort(); }
static void miss_12(void) { LOGI("falta en el driver: %s", k_names[12]); vlog("falta en el driver: %s", k_names[12]); abort(); }
static void miss_13(void) { LOGI("falta en el driver: %s", k_names[13]); vlog("falta en el driver: %s", k_names[13]); abort(); }
static void miss_14(void) { LOGI("falta en el driver: %s", k_names[14]); vlog("falta en el driver: %s", k_names[14]); abort(); }
static void miss_15(void) { LOGI("falta en el driver: %s", k_names[15]); vlog("falta en el driver: %s", k_names[15]); abort(); }
static void miss_16(void) { LOGI("falta en el driver: %s", k_names[16]); vlog("falta en el driver: %s", k_names[16]); abort(); }
static void miss_17(void) { LOGI("falta en el driver: %s", k_names[17]); vlog("falta en el driver: %s", k_names[17]); abort(); }
static void miss_18(void) { LOGI("falta en el driver: %s", k_names[18]); vlog("falta en el driver: %s", k_names[18]); abort(); }
static void miss_19(void) { LOGI("falta en el driver: %s", k_names[19]); vlog("falta en el driver: %s", k_names[19]); abort(); }
static void miss_20(void) { LOGI("falta en el driver: %s", k_names[20]); vlog("falta en el driver: %s", k_names[20]); abort(); }
static void miss_21(void) { LOGI("falta en el driver: %s", k_names[21]); vlog("falta en el driver: %s", k_names[21]); abort(); }
static void miss_22(void) { LOGI("falta en el driver: %s", k_names[22]); vlog("falta en el driver: %s", k_names[22]); abort(); }
static void miss_23(void) { LOGI("falta en el driver: %s", k_names[23]); vlog("falta en el driver: %s", k_names[23]); abort(); }
static void miss_24(void) { LOGI("falta en el driver: %s", k_names[24]); vlog("falta en el driver: %s", k_names[24]); abort(); }
static void miss_25(void) { LOGI("falta en el driver: %s", k_names[25]); vlog("falta en el driver: %s", k_names[25]); abort(); }
static void miss_26(void) { LOGI("falta en el driver: %s", k_names[26]); vlog("falta en el driver: %s", k_names[26]); abort(); }
static void miss_27(void) { LOGI("falta en el driver: %s", k_names[27]); vlog("falta en el driver: %s", k_names[27]); abort(); }
static void miss_28(void) { LOGI("falta en el driver: %s", k_names[28]); vlog("falta en el driver: %s", k_names[28]); abort(); }
static void miss_29(void) { LOGI("falta en el driver: %s", k_names[29]); vlog("falta en el driver: %s", k_names[29]); abort(); }
static void miss_30(void) { LOGI("falta en el driver: %s", k_names[30]); vlog("falta en el driver: %s", k_names[30]); abort(); }
static void miss_31(void) { LOGI("falta en el driver: %s", k_names[31]); vlog("falta en el driver: %s", k_names[31]); abort(); }
static void miss_32(void) { LOGI("falta en el driver: %s", k_names[32]); vlog("falta en el driver: %s", k_names[32]); abort(); }
static void miss_33(void) { LOGI("falta en el driver: %s", k_names[33]); vlog("falta en el driver: %s", k_names[33]); abort(); }
static void miss_34(void) { LOGI("falta en el driver: %s", k_names[34]); vlog("falta en el driver: %s", k_names[34]); abort(); }
static void miss_35(void) { LOGI("falta en el driver: %s", k_names[35]); vlog("falta en el driver: %s", k_names[35]); abort(); }
static void miss_36(void) { LOGI("falta en el driver: %s", k_names[36]); vlog("falta en el driver: %s", k_names[36]); abort(); }
static void miss_37(void) { LOGI("falta en el driver: %s", k_names[37]); vlog("falta en el driver: %s", k_names[37]); abort(); }
static void miss_38(void) { LOGI("falta en el driver: %s", k_names[38]); vlog("falta en el driver: %s", k_names[38]); abort(); }
static void miss_39(void) { LOGI("falta en el driver: %s", k_names[39]); vlog("falta en el driver: %s", k_names[39]); abort(); }
static void miss_40(void) { LOGI("falta en el driver: %s", k_names[40]); vlog("falta en el driver: %s", k_names[40]); abort(); }
static void miss_41(void) { LOGI("falta en el driver: %s", k_names[41]); vlog("falta en el driver: %s", k_names[41]); abort(); }
static void miss_42(void) { LOGI("falta en el driver: %s", k_names[42]); vlog("falta en el driver: %s", k_names[42]); abort(); }
static void miss_43(void) { LOGI("falta en el driver: %s", k_names[43]); vlog("falta en el driver: %s", k_names[43]); abort(); }
static void miss_44(void) { LOGI("falta en el driver: %s", k_names[44]); vlog("falta en el driver: %s", k_names[44]); abort(); }
static void miss_45(void) { LOGI("falta en el driver: %s", k_names[45]); vlog("falta en el driver: %s", k_names[45]); abort(); }
static void miss_46(void) { LOGI("falta en el driver: %s", k_names[46]); vlog("falta en el driver: %s", k_names[46]); abort(); }
static void miss_47(void) { LOGI("falta en el driver: %s", k_names[47]); vlog("falta en el driver: %s", k_names[47]); abort(); }
static void miss_48(void) { LOGI("falta en el driver: %s", k_names[48]); vlog("falta en el driver: %s", k_names[48]); abort(); }
static void miss_49(void) { LOGI("falta en el driver: %s", k_names[49]); vlog("falta en el driver: %s", k_names[49]); abort(); }
static void miss_50(void) { LOGI("falta en el driver: %s", k_names[50]); vlog("falta en el driver: %s", k_names[50]); abort(); }
static void miss_51(void) { LOGI("falta en el driver: %s", k_names[51]); vlog("falta en el driver: %s", k_names[51]); abort(); }
static void miss_52(void) { LOGI("falta en el driver: %s", k_names[52]); vlog("falta en el driver: %s", k_names[52]); abort(); }
static void miss_53(void) { LOGI("falta en el driver: %s", k_names[53]); vlog("falta en el driver: %s", k_names[53]); abort(); }
static void miss_54(void) { LOGI("falta en el driver: %s", k_names[54]); vlog("falta en el driver: %s", k_names[54]); abort(); }
static void miss_55(void) { LOGI("falta en el driver: %s", k_names[55]); vlog("falta en el driver: %s", k_names[55]); abort(); }
static void miss_56(void) { LOGI("falta en el driver: %s", k_names[56]); vlog("falta en el driver: %s", k_names[56]); abort(); }
static void miss_57(void) { LOGI("falta en el driver: %s", k_names[57]); vlog("falta en el driver: %s", k_names[57]); abort(); }
static void miss_58(void) { LOGI("falta en el driver: %s", k_names[58]); vlog("falta en el driver: %s", k_names[58]); abort(); }
static void miss_59(void) { LOGI("falta en el driver: %s", k_names[59]); vlog("falta en el driver: %s", k_names[59]); abort(); }
static void miss_60(void) { LOGI("falta en el driver: %s", k_names[60]); vlog("falta en el driver: %s", k_names[60]); abort(); }
static void miss_61(void) { LOGI("falta en el driver: %s", k_names[61]); vlog("falta en el driver: %s", k_names[61]); abort(); }
static void miss_62(void) { LOGI("falta en el driver: %s", k_names[62]); vlog("falta en el driver: %s", k_names[62]); abort(); }
static void miss_63(void) { LOGI("falta en el driver: %s", k_names[63]); vlog("falta en el driver: %s", k_names[63]); abort(); }
static void miss_64(void) { LOGI("falta en el driver: %s", k_names[64]); vlog("falta en el driver: %s", k_names[64]); abort(); }
static void miss_65(void) { LOGI("falta en el driver: %s", k_names[65]); vlog("falta en el driver: %s", k_names[65]); abort(); }
static void miss_66(void) { LOGI("falta en el driver: %s", k_names[66]); vlog("falta en el driver: %s", k_names[66]); abort(); }
static void miss_67(void) { LOGI("falta en el driver: %s", k_names[67]); vlog("falta en el driver: %s", k_names[67]); abort(); }
static void miss_68(void) { LOGI("falta en el driver: %s", k_names[68]); vlog("falta en el driver: %s", k_names[68]); abort(); }
static void miss_69(void) { LOGI("falta en el driver: %s", k_names[69]); vlog("falta en el driver: %s", k_names[69]); abort(); }
static void miss_70(void) { LOGI("falta en el driver: %s", k_names[70]); vlog("falta en el driver: %s", k_names[70]); abort(); }
static void miss_71(void) { LOGI("falta en el driver: %s", k_names[71]); vlog("falta en el driver: %s", k_names[71]); abort(); }
static void miss_72(void) { LOGI("falta en el driver: %s", k_names[72]); vlog("falta en el driver: %s", k_names[72]); abort(); }
static void miss_73(void) { LOGI("falta en el driver: %s", k_names[73]); vlog("falta en el driver: %s", k_names[73]); abort(); }
static void miss_74(void) { LOGI("falta en el driver: %s", k_names[74]); vlog("falta en el driver: %s", k_names[74]); abort(); }
static void miss_75(void) { LOGI("falta en el driver: %s", k_names[75]); vlog("falta en el driver: %s", k_names[75]); abort(); }
static void miss_76(void) { LOGI("falta en el driver: %s", k_names[76]); vlog("falta en el driver: %s", k_names[76]); abort(); }
static void miss_77(void) { LOGI("falta en el driver: %s", k_names[77]); vlog("falta en el driver: %s", k_names[77]); abort(); }
static void miss_78(void) { LOGI("falta en el driver: %s", k_names[78]); vlog("falta en el driver: %s", k_names[78]); abort(); }
static void miss_79(void) { LOGI("falta en el driver: %s", k_names[79]); vlog("falta en el driver: %s", k_names[79]); abort(); }
static void miss_80(void) { LOGI("falta en el driver: %s", k_names[80]); vlog("falta en el driver: %s", k_names[80]); abort(); }
static void miss_81(void) { LOGI("falta en el driver: %s", k_names[81]); vlog("falta en el driver: %s", k_names[81]); abort(); }
static void miss_82(void) { LOGI("falta en el driver: %s", k_names[82]); vlog("falta en el driver: %s", k_names[82]); abort(); }
static void miss_83(void) { LOGI("falta en el driver: %s", k_names[83]); vlog("falta en el driver: %s", k_names[83]); abort(); }
static void miss_84(void) { LOGI("falta en el driver: %s", k_names[84]); vlog("falta en el driver: %s", k_names[84]); abort(); }
static void miss_85(void) { LOGI("falta en el driver: %s", k_names[85]); vlog("falta en el driver: %s", k_names[85]); abort(); }
static void miss_86(void) { LOGI("falta en el driver: %s", k_names[86]); vlog("falta en el driver: %s", k_names[86]); abort(); }
static void miss_87(void) { LOGI("falta en el driver: %s", k_names[87]); vlog("falta en el driver: %s", k_names[87]); abort(); }
static void miss_88(void) { LOGI("falta en el driver: %s", k_names[88]); vlog("falta en el driver: %s", k_names[88]); abort(); }
static void miss_89(void) { LOGI("falta en el driver: %s", k_names[89]); vlog("falta en el driver: %s", k_names[89]); abort(); }
static void miss_90(void) { LOGI("falta en el driver: %s", k_names[90]); vlog("falta en el driver: %s", k_names[90]); abort(); }
static void miss_91(void) { LOGI("falta en el driver: %s", k_names[91]); vlog("falta en el driver: %s", k_names[91]); abort(); }
static void miss_92(void) { LOGI("falta en el driver: %s", k_names[92]); vlog("falta en el driver: %s", k_names[92]); abort(); }
static void miss_93(void) { LOGI("falta en el driver: %s", k_names[93]); vlog("falta en el driver: %s", k_names[93]); abort(); }
static void miss_94(void) { LOGI("falta en el driver: %s", k_names[94]); vlog("falta en el driver: %s", k_names[94]); abort(); }
static void miss_95(void) { LOGI("falta en el driver: %s", k_names[95]); vlog("falta en el driver: %s", k_names[95]); abort(); }
static void miss_96(void) { LOGI("falta en el driver: %s", k_names[96]); vlog("falta en el driver: %s", k_names[96]); abort(); }
static void miss_97(void) { LOGI("falta en el driver: %s", k_names[97]); vlog("falta en el driver: %s", k_names[97]); abort(); }
static void miss_98(void) { LOGI("falta en el driver: %s", k_names[98]); vlog("falta en el driver: %s", k_names[98]); abort(); }
static void miss_99(void) { LOGI("falta en el driver: %s", k_names[99]); vlog("falta en el driver: %s", k_names[99]); abort(); }
static void miss_100(void) { LOGI("falta en el driver: %s", k_names[100]); vlog("falta en el driver: %s", k_names[100]); abort(); }
static void miss_101(void) { LOGI("falta en el driver: %s", k_names[101]); vlog("falta en el driver: %s", k_names[101]); abort(); }
static void miss_102(void) { LOGI("falta en el driver: %s", k_names[102]); vlog("falta en el driver: %s", k_names[102]); abort(); }
static void miss_103(void) { LOGI("falta en el driver: %s", k_names[103]); vlog("falta en el driver: %s", k_names[103]); abort(); }
static void miss_104(void) { LOGI("falta en el driver: %s", k_names[104]); vlog("falta en el driver: %s", k_names[104]); abort(); }
static void miss_105(void) { LOGI("falta en el driver: %s", k_names[105]); vlog("falta en el driver: %s", k_names[105]); abort(); }
static void miss_106(void) { LOGI("falta en el driver: %s", k_names[106]); vlog("falta en el driver: %s", k_names[106]); abort(); }
static void miss_107(void) { LOGI("falta en el driver: %s", k_names[107]); vlog("falta en el driver: %s", k_names[107]); abort(); }
static void miss_108(void) { LOGI("falta en el driver: %s", k_names[108]); vlog("falta en el driver: %s", k_names[108]); abort(); }
static void miss_109(void) { LOGI("falta en el driver: %s", k_names[109]); vlog("falta en el driver: %s", k_names[109]); abort(); }
static void miss_110(void) { LOGI("falta en el driver: %s", k_names[110]); vlog("falta en el driver: %s", k_names[110]); abort(); }
static void miss_111(void) { LOGI("falta en el driver: %s", k_names[111]); vlog("falta en el driver: %s", k_names[111]); abort(); }
static void (*const k_miss[N_SYMS])(void) = {miss_0,miss_1,miss_2,miss_3,miss_4,miss_5,miss_6,miss_7,miss_8,miss_9,miss_10,miss_11,miss_12,miss_13,miss_14,miss_15,miss_16,miss_17,miss_18,miss_19,miss_20,miss_21,miss_22,miss_23,miss_24,miss_25,miss_26,miss_27,miss_28,miss_29,miss_30,miss_31,miss_32,miss_33,miss_34,miss_35,miss_36,miss_37,miss_38,miss_39,miss_40,miss_41,miss_42,miss_43,miss_44,miss_45,miss_46,miss_47,miss_48,miss_49,miss_50,miss_51,miss_52,miss_53,miss_54,miss_55,miss_56,miss_57,miss_58,miss_59,miss_60,miss_61,miss_62,miss_63,miss_64,miss_65,miss_66,miss_67,miss_68,miss_69,miss_70,miss_71,miss_72,miss_73,miss_74,miss_75,miss_76,miss_77,miss_78,miss_79,miss_80,miss_81,miss_82,miss_83,miss_84,miss_85,miss_86,miss_87,miss_88,miss_89,miss_90,miss_91,miss_92,miss_93,miss_94,miss_95,miss_96,miss_97,miss_98,miss_99,miss_100,miss_101,miss_102,miss_103,miss_104,miss_105,miss_106,miss_107,miss_108,miss_109,miss_110,miss_111};

static int exists(const char *p) { return access(p, F_OK) == 0; }

static long fsize(const char *p) {
    struct stat st;
    return stat(p, &st) == 0 ? (long)st.st_size : -1;
}

static int copy_file(const char *src, const char *dst) {
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp", dst);
    FILE *a = fopen(src, "rb");
    if (!a) return 0;
    FILE *b = fopen(tmp, "wb");
    if (!b) { fclose(a); return 0; }
    static char buf[65536];
    size_t n;
    int ok = 1;
    while ((n = fread(buf, 1, sizeof buf, a)) > 0)
        if (fwrite(buf, 1, n, b) != n) { ok = 0; break; }
    fclose(a);
    if (fclose(b) != 0) ok = 0;
    if (!ok) { unlink(tmp); return 0; }
    chmod(tmp, 0755);
    return rename(tmp, dst) == 0;
}

static int read_text(const char *path, char *buf, size_t n) {
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    size_t r = fread(buf, 1, n - 1, f);
    fclose(f);
    buf[r] = 0;
    return (int)r;
}

// libraryName de meta.json (por defecto libvulkan_panfrost.so)
static void lib_name(const char *dir, char *out, size_t n) {
    char p[900], meta[8192];
    snprintf(out, n, "libvulkan_panfrost.so");
    snprintf(p, sizeof p, "%s/meta.json", dir);
    if (!read_text(p, meta, sizeof meta)) return;
    char *k = strstr(meta, "\"libraryName\"");
    if (!k || !(k = strchr(k + 13, ':')) || !(k = strchr(k, '"'))) return;
    k++;
    char *e = strchr(k, '"');
    if (e && e > k && (size_t)(e - k) < n && !memchr(k, '/', e - k)) { memcpy(out, k, e - k); out[e - k] = 0; }
}

// ¿hay un driver en esta carpeta? (library nombrada por meta.json)
static int driver_in(const char *dir, char *lib_out, size_t n, char *path_out, size_t m) {
    lib_name(dir, lib_out, n);
    snprintf(path_out, m, "%s/%s", dir, lib_out);
    return fsize(path_out) > 0;
}

// busca un driver en root y en sus subcarpetas directas
static int find_driver(const char *root, char *path_out, size_t m) {
    char lib[256];
    if (driver_in(root, lib, sizeof lib, path_out, m)) return 1;
    DIR *d = opendir(root);
    if (!d) return 0;
    struct dirent *e;
    int found = 0;
    while (!found && (e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        char sub[900];
        snprintf(sub, sizeof sub, "%s/%s", root, e->d_name);
        struct stat st;
        if (stat(sub, &st) == 0 && S_ISDIR(st.st_mode) && driver_in(sub, lib, sizeof lib, path_out, m)) found = 1;
    }
    closedir(d);
    return found;
}

static void *open_custom_driver(void) {
    char pkg[256] = {0};
    FILE *f = fopen("/proc/self/cmdline", "r");
    if (f) { fread(pkg, 1, sizeof pkg - 1, f); fclose(f); }
    if (!pkg[0] || strchr(pkg, '/')) { setstatus("vkshim: paquete desconocido"); return NULL; }

    const char *env = getenv("NIER_DATA");
    char c_ext[600], c_priv[600], c_ext_a[600], c_sd[600];
    snprintf(c_ext, sizeof c_ext, "/storage/emulated/0/P3R_Extracted");
    snprintf(c_sd, sizeof c_sd, "/sdcard/P3R_Extracted");
    snprintf(c_ext_a, sizeof c_ext_a, "/storage/emulated/0/Android/data/%s/files", pkg);
    snprintf(c_priv, sizeof c_priv, "/data/data/%s/files", pkg);
    const char *datas[] = {env, c_ext, c_sd, c_ext_a, c_priv};

    // carpeta de registro: la primera de datos donde se pueda escribir
    for (int i = 0; i < 5; i++) {
        if (!datas[i] || !datas[i][0]) continue;
        char t[800];
        snprintf(t, sizeof t, "%s/vkshim.log", datas[i]);
        FILE *lf = fopen(t, "a");
        if (lf) { fclose(lf); snprintf(g_logpath, sizeof g_logpath, "%s", t); break; }
    }
    vlog("--- vkshim, paquete %s, NIER_DATA=%s", pkg, env ? env : "(sin definir)");

    for (int i = 0; i < 5; i++) {
        if (!datas[i] || !datas[i][0]) continue;
        char off[800];
        snprintf(off, sizeof off, "%s/no_custom_driver", datas[i]);
        if (exists(off)) { setstatus("vkshim: interruptor %s, driver del sistema", off); return NULL; }
    }
    if (exists("/sdcard/NieR/no_custom_driver")) { setstatus("vkshim: interruptor no_custom_driver, driver del sistema"); return NULL; }

    char src[1000] = {0};
    int privdir = 0;
    for (int i = 0; i < 5 && !src[0]; i++) {
        if (!datas[i] || !datas[i][0]) continue;
        char root[800];
        snprintf(root, sizeof root, "%s/gpu_driver", datas[i]);
        int ok = find_driver(root, src, sizeof src);
        vlog("busco en %s: %s", root, ok ? src : "nada");
        if (ok) privdir = (i == 4);
        else src[0] = 0;
    }
    if (!src[0]) { setstatus("vkshim: no hay driver en gpu_driver (ni en datos ni en el paquete), driver del sistema"); return NULL; }

    char dst[1000];
    const char *use = src;
    int copied = 0;
    long ss = fsize(src);
    if (!privdir) {  // fuera de /data/data: copiar a una carpeta propia del paquete para poder dlopen
        char root[700];
        snprintf(root, sizeof root, "%s/gpu_driver_run", c_priv);
        mkdir(c_priv, 0700);
        mkdir(root, 0700);
        const char *base = strrchr(src, '/');
        snprintf(dst, sizeof dst, "%s%s", root, base ? base : "/libvulkan_panfrost.so");
        if (fsize(dst) != ss) {
            if (!copy_file(src, dst)) {
                setstatus("vkshim: no se pudo copiar %s a %s (errno %d), driver del sistema", src, dst, errno);
                return NULL;
            }
            copied = 1;
        }
        use = dst;
    }
    void *h = dlopen(use, RTLD_NOW | RTLD_LOCAL);
    if (!h) { setstatus("vkshim: dlopen %s fallo: %s", use, dlerror()); return NULL; }
    setstatus("vkshim: driver PanVK cargado desde %s (origen %s, %ld bytes%s)", use, src, ss, copied ? ", copiado ahora" : "");
    return h;
}

__attribute__((constructor)) static void vkshim_init(void) {
    void *h = open_custom_driver();
    if (!h) {
        char tail[600];
        snprintf(tail, sizeof tail, "%s", g_status);
        h = dlopen("libvulkan.so", RTLD_NOW | RTLD_LOCAL);
        setstatus("%s; libvulkan.so del sistema -> %p", tail, h);
    }
    LOGI("%s", g_status);
    typedef void *(*icd_gipa_t)(void *, const char *);
    icd_gipa_t icd = h ? (icd_gipa_t)dlsym(h, "vk_icdGetInstanceProcAddr") : NULL;
    int faltan = 0;
    for (int i = 0; i < N_SYMS; i++) {
        void *p = h ? dlsym(h, k_names[i]) : NULL;
        if (!p && icd) p = icd(NULL, k_names[i]);
        if (!p) { faltan++; vlog("sin resolver: %s", k_names[i]); }
        g_tbl[i] = p ? p : (void *)k_miss[i];
    }
    vlog("símbolos sin resolver: %d de %d (vk_icdGetInstanceProcAddr %s)", faltan, N_SYMS, icd ? "sí" : "no");
}
