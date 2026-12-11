// lower/borrow_classify.cpp —— borrow 遍的运行时调用/新分配/根分类（0.745）
//
// 从 borrow.cpp 拆出（文件规模预算）：纯分析函数，无外部状态。
#include "lower/borrow_internal.h"

#include <cstdlib>
#include "typecheck/types.h"

namespace pyadamas {

// ── 运行时调用分类 ──────────────────────────────────────────────


RtClass classify_rt(RtFn f, int& recv) {
    recv = 0;
    switch (f) {
        // ── list 修改类（接收者 args[0]；shuffle 是 args[1]）──
        case RtFn::ListAppend: case RtFn::ListSet: case RtFn::ListSetLen:
        case RtFn::ListPrep: case RtFn::ListInsert: case RtFn::ListReverse:
        case RtFn::ListSort: case RtFn::ListExtend: case RtFn::ListInplaceRepeat:
        case RtFn::ListSliceAssign: case RtFn::ListSliceDel: case RtFn::ListDelIndex:
        case RtFn::ListCopyRange: case RtFn::ListFill:
        // R20：B2 的原地后缀收缩也改根容器（释放被丢弃区间的元素引用）。
        // 借用安全由 borrow.cpp 的 shrink liveness 检查兜住，不能当 Pure。
        case RtFn::ListSelfSuffix:
        // R54：fresh-slice 融合的复用入口会就地改旧表的 len/data（等价于
        // 「新建 + 拷贝 + 释放旧表」），按 list 修改类处理。
        case RtFn::ListSliceReuse:
            return RtClass::ListMut;
        case RtFn::RandShuffle: case RtFn::RandGShuffle:
            recv = 1; return RtClass::ListMut;
        // ── 可挂起 / 并发整类 ──
        case RtFn::GenNext: case RtFn::GenNextOpt: case RtFn::GenSend:
        case RtFn::GenSendOpt: case RtFn::GenThrow: case RtFn::GenThrowOpt:
        case RtFn::GenClose: case RtFn::HandlerSuspend: case RtFn::HandlerRearm:
        case RtFn::HandlerFree:
        case RtFn::AsyncioRun: case RtFn::AsyncioSleep: case RtFn::AsyncioGather:
        case RtFn::AsyncioCreateTask: case RtFn::AsyncioTaskDone:
        case RtFn::AsyncioTaskCancel: case RtFn::AsyncioTaskResult:
        case RtFn::AsyncioTaskException: case RtFn::AsyncioTaskCancelled:
        case RtFn::AsyncioWaitFd: case RtFn::AsyncioWaitFor:
        case RtFn::AsyncGenANext: case RtFn::AsyncGenAsend:
        case RtFn::AsyncGenAClose: case RtFn::AsyncGenAthrow:
        case RtFn::AsyncioFutureNew: case RtFn::FutureSetResult:
        case RtFn::FutureSetException: case RtFn::FutureSetExceptionValue:
        case RtFn::FutureAddCallback: case RtFn::FutureDone: case RtFn::FutureCancel:
        case RtFn::FutureResult: case RtFn::FutureException: case RtFn::FutureCancelled:
        case RtFn::EventNew: case RtFn::EventSet: case RtFn::EventIsSet: case RtFn::EventWait:
        case RtFn::LockNew: case RtFn::LockAcquire: case RtFn::LockRelease: case RtFn::LockLocked:
        case RtFn::QueueNew: case RtFn::QueuePut: case RtFn::QueueGet: case RtFn::QueueQsize:
        case RtFn::QueueEmpty: case RtFn::QueueFull: case RtFn::QueueJoin:
        case RtFn::QueueTaskDone: case RtFn::QueuePutNowait: case RtFn::QueueGetNowait:
        case RtFn::AsyncTimeoutNew: case RtFn::TimeoutEnter: case RtFn::TimeoutExit:
        case RtFn::TimeoutExpired:
        case RtFn::TaskGroupNew: case RtFn::TaskGroupAdd: case RtFn::TaskGroupExit:
        case RtFn::TaskGroupCancel:
        case RtFn::SemNew: case RtFn::SemAcquire: case RtFn::SemRelease: case RtFn::SemLocked:
        case RtFn::VtSpawn: case RtFn::VtJoin: case RtFn::VtSleep:
        case RtFn::ChanNew: case RtFn::ChanSend: case RtFn::ChanRecv:
        case RtFn::ChanSendF: case RtFn::ChanRecvF:
        case RtFn::CpyCall:
            return RtClass::Susp;
        // ── 同步/输出屏障（RtFn 不接收对象实参）──
        // print 语句降级成的锁/解锁/flush：签名都是 none（降级发 0 实参），
        // 运行时只碰静态 recursive mutex 与 stdout（pa_print_lock 在 M=1
        // 模式下还是空函数），不分配堆对象、不跑用户代码。它们看不到
        // 借用值，更留不住引用；持锁等待也不会释放任何根（借用对象的存活由
        // 容器根持有，与锁无关）。因此按 Pure 处理，而不是落 default→Bad
        // 把含 print 的整个函数挡在借用分析之外（0.899 起的 obj_dispatch
        // __pa_main 就是这样被整函数跳过的）。
        case RtFn::PrintLock: case RtFn::PrintUnlock: case RtFn::PrintFlush:
            return RtClass::Sync;
        // ── 可能跑用户代码的分派入口（仅 FRESHLOCAL 根允许）──
        case RtFn::StrAny: case RtFn::PrintAny: case RtFn::PrintAnyRepr:
        case RtFn::TruthAny: case RtFn::ReprAny: case RtFn::ReprTuple:
        case RtFn::ReprDictAny: case RtFn::HashValue: case RtFn::StrPercentFormat:
        case RtFn::StrMethod: case RtFn::BytesMethod:
        case RtFn::AnyFromF64: case RtFn::AnyIsFloat: case RtFn::AnyToF64:
        case RtFn::AnyToI64: case RtFn::AnyArith: case RtFn::AnyNeg: case RtFn::AnyCmp:
        case RtFn::AnyArithT: case RtFn::AnyNegT: case RtFn::AnyCmpT:
        case RtFn::AnyIsFloatT: case RtFn::AnyToF64T: case RtFn::AnyToI64T:
        case RtFn::AnyLoadTag: case RtFn::AnyIterList: case RtFn::AnyTypeIs:
        case RtFn::AnyDictItems:
        // P5 收尾：内建 getattr()/hasattr() 的完整解析入口。getattr 的链可能
        // 调 __getattribute__/__getattr__（跑用户代码）；hasattr 只探表。
        case RtFn::DynGetAttrOr: case RtFn::DynGetAttrNeed:
        case RtFn::FuncReduce: case RtFn::FuncReduceF: case RtFn::RegexSubFn:
        case RtFn::JsonDumps: case RtFn::DYLIBLoad: case RtFn::DYLIBClose:
            return RtClass::Dispatch;
        // ── 纯入口：不修改 list/tuple、不跑用户代码 ──
        case RtFn::ListNew: case RtFn::ListGet: case RtFn::ListContains: case RtFn::ListEq:
        case RtFn::ListIndex: case RtFn::ListCount: case RtFn::ListSumI64: case RtFn::ListSumF64:
        case RtFn::ListMinI64: case RtFn::ListMaxI64: case RtFn::ListSlice: case RtFn::ListCopy:
        case RtFn::ListReversed: case RtFn::SortedList: case RtFn::ListSortedBy:
        case RtFn::ListSliceReuseOk:  // R54：只读判定（rc/种类/区间/容量）
        case RtFn::ListRepeat:
        case RtFn::StrConcat: case RtFn::StrCharAt: case RtFn::StrCharAtCursor:
        case RtFn::StrSlice: case RtFn::StrLenBytes: case RtFn::StrToI64: case RtFn::StrToF64:
        case RtFn::StrFromI64: case RtFn::StrFromF64: case RtFn::StrFromBool: case RtFn::StrFromNone:
        case RtFn::StrRepeat: case RtFn::StrEncode: case RtFn::StrToList: case RtFn::StrCapwords:
        case RtFn::StrWrapList:
        case RtFn::BytesAt: case RtFn::BytesSlice: case RtFn::BytesConcat: case RtFn::BytesRepeat:
        case RtFn::BytesDecode: case RtFn::BytesToList: case RtFn::BytesFromList: case RtFn::BytesZeros:
        case RtFn::Ord: case RtFn::Chr: case RtFn::IntToBase: case RtFn::IntBitLength:
        case RtFn::AbsI64: case RtFn::RoundF64: case RtFn::RoundI64:
        case RtFn::PrintI64: case RtFn::PrintU64: case RtFn::PrintF64:
        case RtFn::PrintBool: case RtFn::PrintStr:
        case RtFn::PrintBytes: case RtFn::PrintNone: case RtFn::PrintSep: case RtFn::PrintEnd:
        case RtFn::Panic: case RtFn::PanicDiv0: case RtFn::PanicOverflow:
        case RtFn::RcInc: case RtFn::RcDec: case RtFn::RcDecExit:
        case RtFn::RcIncUnknown: case RtFn::RcDecUnknown:
        case RtFn::GcWriteBarrier: case RtFn::RcTemp: case RtFn::RcTempUnknown:
        case RtFn::RcTempTake: case RtFn::RcMark: case RtFn::RcCleanup:
        case RtFn::RcShutdown: case RtFn::GcShutdown:
        case RtFn::ClosureNew:
        case RtFn::DictNew: case RtFn::DictSet: case RtFn::DictGet: case RtFn::DictGetOr:
        case RtFn::DictGetOpt: case RtFn::DictContains: case RtFn::DictKeyAt:
        case RtFn::DictVersion:
        case RtFn::DictKeys: case RtFn::DictValues: case RtFn::DictItems: case RtFn::DictEq:
        case RtFn::DictCopy: case RtFn::DictFromPairs: case RtFn::DictPop: case RtFn::DictPopItem:
        case RtFn::DictPopLast: case RtFn::DictRemove: case RtFn::DictClear: case RtFn::DictUpdate:
        case RtFn::SetEq: case RtFn::SetFromList: case RtFn::SetUnion: case RtFn::SetIntersect:
        case RtFn::SetDifference: case RtFn::SetSymDiff: case RtFn::SetIntersectUpdate:
        case RtFn::SetDifferenceUpdate: case RtFn::SetSymdiffUpdate:
        case RtFn::IsInstance: case RtFn::IsInstanceClass: case RtFn::IsNamedClass:
        case RtFn::IsException: case RtFn::IsSeq: case RtFn::IsDict: case RtFn::IsStr:
        case RtFn::IsComplex: case RtFn::ObjClassId: case RtFn::ClassName: case RtFn::ClassRepr:
        // ClassNew：只分配一个类对象（rt_class.c pa_class_new），不跑用户
        // 代码、不碰容器。0.474 起算 Pure —— 入口模块建类对象很常见，
        // 落 Bad 会把整个 __pa_main 的借用分析挡掉（obj_dispatch 就是）。
        case RtFn::ClassNew:
        case RtFn::ClassCtor: case RtFn::ClassMethod: case RtFn::SuperLookup:
        case RtFn::AttrGet: case RtFn::AttrHas: case RtFn::AttrDict: case RtFn::AttrSet:
        case RtFn::DynHasAttr:
        case RtFn::ComplexNew: case RtFn::ComplexAdd: case RtFn::ComplexSub: case RtFn::ComplexMul:
        case RtFn::ComplexDiv: case RtFn::ComplexNeg: case RtFn::ComplexAbs: case RtFn::ComplexStr:
        case RtFn::ComplexEq: case RtFn::ComplexTruth:
        case RtFn::FmtI64: case RtFn::FmtBool: case RtFn::FmtF64: case RtFn::FmtStr:
        case RtFn::FmtComplex: case RtFn::ReprStr:
        case RtFn::MathSqrt: case RtFn::MathFloor: case RtFn::MathCeil: case RtFn::MathFabs:
        case RtFn::MathSin: case RtFn::MathCos: case RtFn::MathTan: case RtFn::MathLog:
        case RtFn::MathLog2: case RtFn::MathLog10: case RtFn::MathExp: case RtFn::MathPow:
        case RtFn::MathFmod: case RtFn::MathAtan2: case RtFn::MathHypot: case RtFn::MathDegrees:
        case RtFn::MathRadians: case RtFn::MathTrunc: case RtFn::MathCopysign: case RtFn::MathIsnan:
        case RtFn::MathIsinf: case RtFn::MathIsfinite: case RtFn::MathFactorial: case RtFn::MathGcd:
        case RtFn::MathLcm: case RtFn::MathFsum: case RtFn::HashF64: case RtFn::MathAcos:
        case RtFn::MathAsin: case RtFn::MathAtan: case RtFn::MathAcosh: case RtFn::MathAsinh:
        case RtFn::MathAtanh: case RtFn::MathCbrt: case RtFn::MathCosh: case RtFn::MathSinh:
        case RtFn::MathTanh: case RtFn::MathExp2: case RtFn::MathExpm1: case RtFn::MathLog1p:
        case RtFn::MathErf: case RtFn::MathErfc: case RtFn::MathGamma: case RtFn::MathLgamma:
        case RtFn::MathUlp: case RtFn::MathNextafter: case RtFn::MathRemainder: case RtFn::MathLdexp:
        case RtFn::MathFma: case RtFn::MathIsclose: case RtFn::MathFrexp: case RtFn::MathModf:
        case RtFn::MathIsqrt: case RtFn::MathComb: case RtFn::MathPerm: case RtFn::MathProd:
        case RtFn::MathSumprod: case RtFn::MathDist:
        case RtFn::SysArgv: case RtFn::SysExit: case RtFn::SysStream:
        case RtFn::SysExecutable:
        case RtFn::LangGapsEnable: case RtFn::ExcInfo: case RtFn::TbFrames:
        case RtFn::ReprSet: case RtFn::ReprBytes:
        case RtFn::HandlerPush: case RtFn::HandlerLeave: case RtFn::HandlerDiscard:
        case RtFn::ExcMatches: case RtFn::ExcAccept: case RtFn::ExcAcceptValue:
        case RtFn::ExcAcceptInstance: case RtFn::ExcDone: case RtFn::ExcEnter: case RtFn::ExcLeave:
        case RtFn::ExcClear: case RtFn::ExcReraise: case RtFn::ExcTakeValue:
        case RtFn::ExcReraiseValueIf: case RtFn::ExcTypeName: case RtFn::ExcValueTypeName:
        case RtFn::ExcMessage: case RtFn::ExcValueArgs: case RtFn::ExcValueStr:
        case RtFn::ExcValueCause: case RtFn::ExcValueNew: case RtFn::ExcValueNewArgs:
        case RtFn::ExcRegister:
        case RtFn::RaiseInstance: case RtFn::Raise: case RtFn::RaiseOwn: case RtFn::RaiseArgs:
        case RtFn::RaiseValue:
        case RtFn::RaiseValueFrom: case RtFn::Reraise:
        case RtFn::EhRaise: case RtFn::EhRaiseValueFrom: case RtFn::EhReraise: case RtFn::EhRethrow:
        case RtFn::EhLand: case RtFn::EhEnter: case RtFn::EhLeave:
        case RtFn::RangeNew: case RtFn::RangeLen: case RtFn::RangeFirst: case RtFn::RangeStep:
        case RtFn::RangeStop: case RtFn::RangeGet: case RtFn::RangeContains: case RtFn::RangeEq:
        case RtFn::RangeSumI64: case RtFn::RangeSumF64: case RtFn::RangeMinI64: case RtFn::RangeMaxI64:
        case RtFn::RangeAny: case RtFn::RangeAll: case RtFn::RangeToList: case RtFn::RangeRepr:
        case RtFn::EnumerateList: case RtFn::Zip2List:
        case RtFn::IterChain: case RtFn::IterRepeat: case RtFn::IterProduct:
        case RtFn::IterPermutations: case RtFn::IterCombinations: case RtFn::IterCombinationsWR:
        case RtFn::IterZipLongest: case RtFn::IterAccumulate:
        case RtFn::CollCounter: case RtFn::CollMostCommon: case RtFn::JsonLoads:
        case RtFn::Sha256Digest: case RtFn::Sha256Hex: case RtFn::B64Encode: case RtFn::B64Decode:
        case RtFn::FileOpen: case RtFn::FileConfig: case RtFn::FileEncoding: case RtFn::FileErrors:
        case RtFn::FileRead: case RtFn::FileReadLine: case RtFn::FileReadLines: case RtFn::FileWrite:
        case RtFn::FileWritelines: case RtFn::FileSeek: case RtFn::FileTell: case RtFn::FileTruncate:
        case RtFn::FileFileno: case RtFn::FileIsatty: case RtFn::FileReadable: case RtFn::FileWritable:
        case RtFn::FileSeekable: case RtFn::FileClosed: case RtFn::FileName: case RtFn::FileMode:
        case RtFn::FileClose: case RtFn::FileFlush: case RtFn::Input:
        case RtFn::RandNew: case RtFn::RandSeed: case RtFn::RandNext: case RtFn::RandRandint:
        case RtFn::RandChoice: case RtFn::RandUniform: case RtFn::RandGSeed: case RtFn::RandGNext:
        case RtFn::RandGRandint: case RtFn::RandGChoice: case RtFn::RandGUniform: case RtFn::RandRange:
        case RtFn::RandGetrandbits: case RtFn::RandGauss: case RtFn::RandExpovariate:
        case RtFn::RandTriangular: case RtFn::RandSample: case RtFn::RandChoices:
        case RtFn::OsMkdir: case RtFn::OsRmdir: case RtFn::OsRemove: case RtFn::OsRename:
        case RtFn::OsGetcwd: case RtFn::OsCpuCount: case RtFn::OsPathJoin: case RtFn::OsPathExists:
        case RtFn::OsPathIsdir: case RtFn::OsPathIsfile: case RtFn::OsGetpid: case RtFn::OsChdir:
        case RtFn::OsChmod: case RtFn::OsAccess: case RtFn::OsMakedirs: case RtFn::OsPathRealpath:
        case RtFn::OsPathGetsize: case RtFn::OsPathGetmtime: case RtFn::OsPathSplit:
        case RtFn::OsPathSamefile: case RtFn::OsClose: case RtFn::OsPathIslink: case RtFn::OsListdir:
        case RtFn::OsGetenv: case RtFn::OsPathBasename: case RtFn::OsPathDirname:
        case RtFn::OsPathSplitext: case RtFn::OsPathNormpath: case RtFn::OsPathAbspath:
        case RtFn::OsPathExpanduser:
        case RtFn::SubprocessRun: case RtFn::SubprocessReturnCode: case RtFn::SubprocessStdout:
        case RtFn::SubprocessStderr: case RtFn::PopenNew: case RtFn::PopenPid:
        case RtFn::PopenReturnCode: case RtFn::PopenStdout: case RtFn::PopenStderr:
        case RtFn::PopenStdin: case RtFn::PopenWait: case RtFn::PopenKill: case RtFn::PopenTerminate:
        case RtFn::PopenSendSignal: case RtFn::PopenCommunicate:
        case RtFn::TimeTime: case RtFn::TimeMonotonic: case RtFn::TimePerfCounter: case RtFn::TimeSleep:
        case RtFn::RegexCompile: case RtFn::RegexSearchStr: case RtFn::RegexSearch:
        case RtFn::RegexFindAllStr: case RtFn::RegexFindAllGroupsStr: case RtFn::RegexFindAll:
        case RtFn::RegexSubStr: case RtFn::RegexSub: case RtFn::RegexSplitStr: case RtFn::RegexSplit:
        case RtFn::RegexEscape: case RtFn::RegexPatternGroups: case RtFn::RegexPatternFlags:
        case RtFn::RegexPatternStr: case RtFn::RegexFindIter: case RtFn::RegexFindIterStr:
        case RtFn::RegexExpand: case RtFn::RegexGroup: case RtFn::RegexGroupStr: case RtFn::RegexGroups:
        case RtFn::RegexGroupDict: case RtFn::RegexLastIndex: case RtFn::RegexLastGroup:
        case RtFn::RegexStart: case RtFn::RegexEnd: case RtFn::RegexSpan:
        case RtFn::DateNew: case RtFn::DateTimeNew: case RtFn::DateTimeNow: case RtFn::DateTimeField:
        case RtFn::DateTimeIsoformat: case RtFn::DateTimeStrftime: case RtFn::TimeDeltaNew:
        case RtFn::TimeDeltaField: case RtFn::TimeDeltaTotalSeconds: case RtFn::TimeDeltaCmp:
        case RtFn::TimeDeltaAdd: case RtFn::TimeDeltaSub: case RtFn::TimeDeltaMul: case RtFn::TimeDeltaNeg:
        case RtFn::TimeDeltaFloorDivInt: case RtFn::TimeDeltaTrueDivInt: case RtFn::TimeDeltaFloorDivTD:
        case RtFn::TimeDeltaTrueDivTD: case RtFn::TimeDeltaStr: case RtFn::DateTimeReplace:
        case RtFn::DateTimeAddDelta: case RtFn::DateTimeDiff: case RtFn::DateTimeCmp:
        case RtFn::PathNew: case RtFn::PathStr: case RtFn::PathJoin: case RtFn::PathName:
        case RtFn::PathStem: case RtFn::PathSuffix: case RtFn::PathParent: case RtFn::PathExists:
        case RtFn::PathIsFile: case RtFn::PathIsDir: case RtFn::PathReadText: case RtFn::PathWriteText:
        case RtFn::PathIterdir: case RtFn::PathGlob: case RtFn::PathMkdir: case RtFn::PathWithSuffix:
        case RtFn::PathParts: case RtFn::PathReadBytes: case RtFn::PathWriteBytes:
        case RtFn::PathIsAbsolute: case RtFn::PathRelativeTo: case RtFn::PathResolve:
        case RtFn::PathAbsolute: case RtFn::PathTouch:
        case RtFn::DequeNew: case RtFn::DequeFromList: case RtFn::DequeToList: case RtFn::DequeLen:
        case RtFn::DequeMaxlen: case RtFn::DequeGet: case RtFn::DequeCount: case RtFn::DequeIndex:
        case RtFn::DequeCopy: case RtFn::DequeAppend: case RtFn::DequeAppendLeft: case RtFn::DequePop:
        case RtFn::DequePopleft: case RtFn::DequeSet: case RtFn::DequeRotate: case RtFn::DequeClear:
        case RtFn::DequeExtend: case RtFn::DequeExtendLeft: case RtFn::DequeRemove:
        case RtFn::DequeInsert: case RtFn::DequeReverse:
        case RtFn::VtShutdown:
            return RtClass::Pure;
        default:
            // DictSetDefaultFactory（defaultdict 工厂：DictGet 会调它）与
            // 未来新增的未知编号一律落这里 → 整函数跳过。
            return RtClass::Bad;
    }
}

bool is_fresh_alloc(const Inst* in) {
    if (!in) return false;
    if (in->op == IrOp::MakeList || in->op == IrOp::MakeTuple || in->op == IrOp::StructNew)
        return true;
    if (in->op == IrOp::CallRt) {
        switch (static_cast<RtFn>(in->imm)) {
            case RtFn::ListNew: case RtFn::DictNew: case RtFn::DequeNew:
            case RtFn::RangeNew: case RtFn::ClosureNew:
                return true;
            default: return false;
        }
    }
    return false;
}

bool is_container_ty(const TypePtr& t) {
    return t && (t->kind == TyKind::List || t->kind == TyKind::Tuple);
}

bool contains_class(const TypePtr& t) {
    if (!t) return false;
    if (t->kind == TyKind::Class) return true;
    for (const auto& sub : t->sub)
        if (contains_class(sub)) return true;
    return false;
}



// 入口模块私有全局：除 __pa_main 外没有任何函数 Load/StoreGlobal，且全模块
// 没有 GlobalAddr。与 opt/global_promote.cpp 的 entry_private_globals 同口径。
std::vector<char> entry_private_globals_of(const IRModule& m) {
    std::vector<char> priv(m.globals.size(), 1);
    for (const auto& fptr : m.funcs) {
        const IRFunction& f = *fptr;
        const bool entry = f.name == "__pa_main";
        for (const auto& b : f.blocks) {
            for (const auto& in : b.insts) {
                if (in.idx < 0 || static_cast<size_t>(in.idx) >= priv.size()) continue;
                if (in.op == IrOp::GlobalAddr) {
                    priv[static_cast<size_t>(in.idx)] = 0;
                    continue;
                }
                if (!entry && (in.op == IrOp::LoadGlobal || in.op == IrOp::StoreGlobal))
                    priv[static_cast<size_t>(in.idx)] = 0;
            }
        }
    }
    return priv;
}

}  // namespace pyadamas
