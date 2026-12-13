// backend/call_rt.cpp —— 运行期调用的实参装填
//
// gen_call_rt 的 case 按实参形态（整数/浮点/混合）分组后搬到这里：
// 每个 gen_rt_* 只负责把实参搬进对应寄存器，调用序列和返回值落盘
// 仍由 backend/call.cpp 的 gen_call_rt 负责。
#include <charconv>
#include "backend/impl.h"

namespace pyadamas {


void AsmGen::gen_rt_args(const Inst& in, RtFn fn) {
    switch (fn) {
        case RtFn::ClassNameAny:     // (ptr|cid) -> str
            gen_rt_i1(in);
            break;
        case RtFn::AnyAsList:        // (value) -> list*
        case RtFn::ZipStar:          // (list*) -> list*
            gen_rt_i1(in);
            break;
        case RtFn::EhLand:
            // landing pad 入口：展开包装指针由 personality 放进 %rax（GR0），
            // 不占普通实参位；直接搬到第一个整型实参寄存器。
            emit2("movq", "%rax", arg_reg_i(0));
            break;
        case RtFn::EhEnter:
        case RtFn::EhLeave:
        case RtFn::StrFromNone:
        case RtFn::PanicDiv0:
        case RtFn::PanicOverflow:
        case RtFn::PrintNone:
        case RtFn::PrintSep:
        case RtFn::PrintEnd:
        case RtFn::RcMark:
        case RtFn::EhReraise:
        case RtFn::EhRethrow:
        case RtFn::RcShutdown:
        case RtFn::GcShutdown:
        case RtFn::HandlerPush:
        case RtFn::AsyncioFutureNew:
        case RtFn::EventNew:
        case RtFn::LockNew:
        case RtFn::TaskGroupNew:
        case RtFn::ExcAccept:
        case RtFn::ExcAcceptValue:
        case RtFn::ExcAcceptInstance:
        case RtFn::ExcDone:
        case RtFn::ExcClear:
        case RtFn::ExcReraise:
        case RtFn::ExcTakeValue:
        case RtFn::ExcTypeName:
        case RtFn::ExcMessage:
        case RtFn::Reraise:
        case RtFn::SysArgv:
        case RtFn::SysGetRecursionLimit:  // () -> i64
        case RtFn::SysExecutable:   // () -> str*（sys.executable）
        case RtFn::LangGapsEnable:  // P4 块3：() -> void，运行期门控
        case RtFn::ExcInfo:         // P4 块3：() -> list*（sys.exc_info）
        case RtFn::RandGNext:
        case RtFn::OsGetcwd:
        case RtFn::OsCpuCount:
        case RtFn::TimeTime:
        case RtFn::TimeMonotonic:
        case RtFn::TimePerfCounter:
        case RtFn::OsGetpid:
        case RtFn::OsGetuid:
        case RtFn::OsGeteuid:
        case RtFn::OsGetppid:
        case RtFn::TimeTimeNs:
        case RtFn::TimeMonotonicNs:
        case RtFn::TimePerfCounterNs:
        case RtFn::TimeProcessTime:
        case RtFn::RegexPurge:
        case RtFn::OsEnviron:
        case RtFn::PrintLock:
        case RtFn::PrintUnlock:
        case RtFn::PrintFlush:
        case RtFn::VtShutdown:
            gen_rt_none(in);
            break;
        case RtFn::RegexGroups:
        case RtFn::RegexGroupDict:
        case RtFn::RegexLastIndex:
        case RtFn::RegexLastGroup:
        case RtFn::RegexPatternGroups:
        case RtFn::RegexPatternFlags:
        case RtFn::RegexPatternStr:
        case RtFn::RegexEscape:
        case RtFn::OsUrandom:
        case RtFn::OsStrerror:
        case RtFn::RandBytes:
        case RtFn::SysIntern:
        case RtFn::StrFromI64:
        case RtFn::StrFromU64:  // P1 u64：同样只发第 0 个字，零扩展值
        case RtFn::StrAny:
        case RtFn::StrFromBool:
        case RtFn::PrintI64:
        case RtFn::PrintU64:  // P1 u64：单个整型实参，无需额外编组
        case RtFn::PrintAny:
        case RtFn::PrintAnyRepr:
        case RtFn::TruthAny:
        case RtFn::PrintBool:
        case RtFn::Panic:
        case RtFn::RcInc:
        case RtFn::RcDec:
        case RtFn::RcDecExit:
        case RtFn::RcTemp:
        case RtFn::RcTempUnknown:
        case RtFn::RcTempTake:
        case RtFn::RcCleanup:
        case RtFn::RcIncUnknown:
        case RtFn::RcDecUnknown:
        case RtFn::GcWriteBarrier:
        case RtFn::DictKeys:
        case RtFn::DictValues:
        case RtFn::DictItems:
        case RtFn::DictPopItem:
        case RtFn::DictPopLast:
        case RtFn::DictClear:
        case RtFn::DictCopy:
        case RtFn::BytesHex:
        case RtFn::IsSeq:
        case RtFn::IsDict:
        case RtFn::IsStr:
        case RtFn::IsComplex:
        case RtFn::ListMinI64:
        case RtFn::ListMaxI64:
        case RtFn::StrToList:
        case RtFn::StrCapwords:
        case RtFn::Sha256Digest:
        case RtFn::Sha256Hex:
        case RtFn::B64Decode:
        case RtFn::BytesToList:
        case RtFn::BytesFromList:
        case RtFn::BytesZeros:
        case RtFn::StrWrapList:
        case RtFn::ListCopy:
        case RtFn::ListReversed:
        case RtFn::EnumerateList:
        case RtFn::ListReverse:
        case RtFn::IntBitLength:
        case RtFn::IntBitCount:
        case RtFn::VtSpawn:
        case RtFn::VtJoin:
        case RtFn::VtSleep:
        case RtFn::ChanRecv:
        case RtFn::ChanRecvF:
        case RtFn::FileClose:
        case RtFn::FileFlush:
        case RtFn::FileTell:
        case RtFn::FileFileno:
        case RtFn::FileIsatty:
        case RtFn::FileReadable:
        case RtFn::FileWritable:
        case RtFn::FileSeekable:
        case RtFn::FileClosed:
        case RtFn::FileName:
        case RtFn::FileMode:
        case RtFn::FileEncoding:
        case RtFn::FileErrors:
        case RtFn::Input:
        case RtFn::SysStream:
        case RtFn::HandlerLeave:
        case RtFn::HandlerDiscard:
        case RtFn::ExcMatches:
        case RtFn::ExcValueTypeName:
        case RtFn::ExcValueArgs:
        case RtFn::ExcValueStr:
        case RtFn::ExcValueCause:
        case RtFn::RaiseValue:
        case RtFn::ExcReraiseValueIf:
        case RtFn::AbsI64:
        case RtFn::StrToF64:
        case RtFn::Ord:
        case RtFn::Chr:
        case RtFn::ComplexNeg:
        case RtFn::ComplexAbs:
        case RtFn::ComplexReal:
        case RtFn::ComplexImag:
        case RtFn::ComplexConj:
        case RtFn::ComplexStr:
        case RtFn::ComplexTruth:
        case RtFn::ReprStr:
        case RtFn::MathFactorial:
        case RtFn::MathFsum:
        case RtFn::MathIsqrt:
        case RtFn::MathProd:
        case RtFn::EventSet:
        case RtFn::EventIsSet:
        case RtFn::EventWait:
        case RtFn::LockAcquire:
        case RtFn::LockRelease:
        case RtFn::LockLocked:
        case RtFn::QueueGet:
        case RtFn::QueueQsize:
        case RtFn::QueueEmpty:
        case RtFn::QueueFull:
        case RtFn::QueueJoin:
        case RtFn::QueueTaskDone:
        case RtFn::QueueNew:
        case RtFn::QueueGetNowait:
        case RtFn::TimeoutEnter:
        case RtFn::TimeoutExit:
        case RtFn::TimeoutExpired:
        case RtFn::TaskGroupExit:
        case RtFn::TaskGroupCancel:
        case RtFn::SemAcquire:
        case RtFn::SemRelease:
        case RtFn::SemLocked:
        case RtFn::SemNew:
        case RtFn::GenNext:
        case RtFn::GenClose:
        case RtFn::HandlerSuspend:
        case RtFn::HandlerRearm:
        case RtFn::HandlerFree:
        case RtFn::AsyncioRun:
        case RtFn::AsyncioTaskDone:
        case RtFn::AsyncioTaskCancel:
        case RtFn::AsyncGenANext:
        case RtFn::AsyncGenAClose:
        case RtFn::FutureDone:
        case RtFn::FutureCancel:
        case RtFn::FutureResult:
        case RtFn::FutureException:
        case RtFn::FutureCancelled:
        case RtFn::AsyncioTaskResult:
        case RtFn::AsyncioTaskException:
        case RtFn::AsyncioTaskCancelled:
        case RtFn::RangeLen:
        case RtFn::RangeFirst:
        case RtFn::RangeStep:
        case RtFn::RangeStop:
        case RtFn::RangeMinI64:
        case RtFn::RangeMaxI64:
        case RtFn::RangeAny:
        case RtFn::RangeAll:
        case RtFn::RangeToList:
        case RtFn::RangeRepr:
        case RtFn::ClassCtor:
        case RtFn::ClassName:
        case RtFn::ClassRepr:
        case RtFn::ExcClassObj:   // P4：(name) -> class*
        case RtFn::TbFrames:      // P4 块3：(tb*) -> list*
        case RtFn::ReprSet:       // P4 块4：(set*) -> str*
        case RtFn::ReprBytes:     // P4 块4：(bytes*) -> str*
        case RtFn::SysSetRecursionLimit:
        case RtFn::SysExit:
        case RtFn::SysExitStr:
        case RtFn::PrintStr:
        case RtFn::PrintBytes:
        case RtFn::RandNew:
        case RtFn::RandGSeed:
        case RtFn::RandNext:
        case RtFn::SysFloatInfoI:
        case RtFn::SysFlagField:
        case RtFn::OsUname:
        case RtFn::OsUnameField:
        case RtFn::OsStat:
        case RtFn::OsLstat:
        case RtFn::OsDup:
        case RtFn::OsMkdir:
        case RtFn::OsRmdir:
        case RtFn::OsRemove:
        case RtFn::OsClose:
        case RtFn::OsPathIslink:
        case RtFn::OsPathJoin:
        case RtFn::OsPathExists:
        case RtFn::OsPathIsdir:
        case RtFn::OsPathIsfile:
        case RtFn::OsListdir:
        case RtFn::OsPathBasename:
        case RtFn::OsPathDirname:
        case RtFn::OsPathSplitext:
        case RtFn::OsPathNormpath:
        case RtFn::OsPathAbspath:
        case RtFn::OsPathExpanduser:
        case RtFn::SubprocessReturnCode:
        case RtFn::SubprocessStdout:
        case RtFn::SubprocessStderr:
        case RtFn::RandGChoice:
        case RtFn::RandGShuffle:
        case RtFn::DequeNew:
        case RtFn::DequePop:
        case RtFn::DequePopleft:
        case RtFn::DequeLen:
        case RtFn::BufferLen:
        case RtFn::BufferData:
        case RtFn::DequeMaxlen:
        case RtFn::DequeClear:
        case RtFn::DequeToList:
        case RtFn::DequeReverse:
        case RtFn::DequeCopy:
        case RtFn::OsChdir:
        case RtFn::DYLIBLoad:
        case RtFn::DYLIBClose:
        case RtFn::OsPathRealpath:
        case RtFn::OsPathGetsize:
        case RtFn::OsPathGetmtime:
        case RtFn::OsPathSplit:
        case RtFn::DateTimeNow:
        case RtFn::DateTimeIsoformat:
        case RtFn::DateTimeStr:
        case RtFn::AnyPathStr:
        case RtFn::TimeDeltaTotalSeconds:
        case RtFn::TimeDeltaNeg:
        case RtFn::TimeDeltaStr:
        case RtFn::PathNew:
        case RtFn::PathStr:
        case RtFn::PathName:
        case RtFn::PathStem:
        case RtFn::PathSuffix:
        case RtFn::PathParent:
        case RtFn::PathExists:
        case RtFn::PathIsFile:
        case RtFn::PathIsDir:
        case RtFn::PathReadBytes:
        case RtFn::PathIsAbsolute:
        case RtFn::PathResolve:
        case RtFn::PathAbsolute:
        case RtFn::PathTouch:
        case RtFn::PathIterdir:
        case RtFn::PathParts:
        case RtFn::PopenPid:
        case RtFn::PopenReturnCode:
        case RtFn::PopenStdout:
        case RtFn::PopenStderr:
        case RtFn::PopenStdin:
        case RtFn::PopenKill:
        case RtFn::PopenTerminate:
        case RtFn::AnyToF64:
        case RtFn::AnyNoneEncode:
        case RtFn::AnyBoolEncode:
        case RtFn::AnyIsNone:
        case RtFn::AnyIntLenient:
        case RtFn::AnyUntagValue:
        case RtFn::AnyEncodeInt:
        case RtFn::AnyEncodeHeap:
        case RtFn::AnyToI64:
        case RtFn::AnyIsFloat:
        case RtFn::AttrDict:
        case RtFn::AnyIterList:
        case RtFn::ReprAny:
        // P3 tag 版：实际在 gen_call_rt 里由 gen_any_tagged 整段发射
        // （tag 装填 + 双字返回），这里只为 switch 穷尽。
        case RtFn::WeakGet:      /* (ref*) -> payload|0 */
        case RtFn::WeakCount:    /* (payload) -> i64 */
        case RtFn::AnyToF64T:
        case RtFn::AnyToI64T:
        case RtFn::AnyIsFloatT:
        case RtFn::AnyLoadTag:
        case RtFn::OsWalk:
        case RtFn::OsSystem:
        case RtFn::TimeMktime:
        case RtFn::TemplateRepr:      // 0.567：(template*) -> str
        case RtFn::TemplateStrings:   // 0.567：(template*) -> list*
        case RtFn::TemplateInterps:
        case RtFn::TemplateValues:
        case RtFn::InterpValue:       // 0.567：(interp*) -> i64 / str
        case RtFn::InterpExpr:
        case RtFn::InterpConv:
        case RtFn::InterpFmt:
        case RtFn::AnyNegT:
        case RtFn::AnyLen:            // (i64) -> i64  unknown 上的 len（0.951）
        case RtFn::ZipNList:          // (list<list>) -> list<tuple>  3+ 参 zip
        case RtFn::FloatFromHex:
        case RtFn::BytesFromHex:
        case RtFn::IntAsRatio:
        case RtFn::ChainFromIterable:
            gen_rt_i1(in);
            break;
        case RtFn::WeakNew:          // (payload, shared) -> ref*
        case RtFn::ClassRegName:     // (cid, name) -> void
            gen_rt_i2(in);
            break;
        case RtFn::ListNew:
        case RtFn::ClassMethod:
        case RtFn::Zip2List:
        case RtFn::EnumerateListStart:
        case RtFn::MathGcd:
        case RtFn::MathLcm:
        case RtFn::MathComb:
        case RtFn::MathPerm:
        case RtFn::MathSumprod:
        case RtFn::MathDist:
        case RtFn::HashValue:
        case RtFn::QueuePut:
        case RtFn::QueuePutNowait:
        case RtFn::TaskGroupAdd:
        case RtFn::FileRead:
        case RtFn::FileWrite:
        case RtFn::FileWritelines:
        case RtFn::FileReadLine:
        case RtFn::FileReadLines:
        case RtFn::FileTruncate:
        case RtFn::CollMostCommon:
        case RtFn::StrRepeat:
        case RtFn::ListRepeat:
        case RtFn::B64Encode:
        case RtFn::IterZipLongest:
        case RtFn::IterAccumulate:
        case RtFn::BytesAt:
        case RtFn::RegexGroupStr:
        case RtFn::RegexExpand:
        case RtFn::RegexFindIter:
        case RtFn::Raise:
        case RtFn::RaiseOwn:
        case RtFn::RaiseArgs:
        case RtFn::ExcEnter:
        case RtFn::AsyncioWaitFd:
        case RtFn::ComplexAdd:
        case RtFn::ComplexSub:
        case RtFn::ComplexMul:
        case RtFn::ComplexDiv:
        case RtFn::ComplexEq:
        case RtFn::ExcValueNew:
        case RtFn::ExcValueNewArgs:
        case RtFn::ExcRegister:
        case RtFn::RaiseValueFrom:
        case RtFn::RaiseInstance:
        case RtFn::FutureSetResult:
        case RtFn::FutureSetException:
        case RtFn::FutureSetExceptionValue:
        case RtFn::FutureAddCallback:
        case RtFn::FmtI64:
        case RtFn::FmtU64:  // P1 u64：(值, spec) 两个实参，与 FmtI64 同形
        case RtFn::FmtBool:
        case RtFn::FmtStr:
        case RtFn::FmtComplex:
        case RtFn::AsyncGenAthrow:
        case RtFn::GenNextOpt:
        case RtFn::GenThrow:
        case RtFn::AsyncGenAsend:
        case RtFn::SetEq:
        case RtFn::DictGetOpt:
        case RtFn::RangeGet:
        case RtFn::ReprDictAny:
        case RtFn::ReprTuple:
        case RtFn::RangeContains:
        case RtFn::RangeEq:
        case RtFn::RangeSumI64:
        case RtFn::RandSeed:
        case RtFn::RandChoice:
        case RtFn::RandShuffle:
        case RtFn::RandGRandint:
        case RtFn::DequeFromList:
        case RtFn::DequeAppend:
        case RtFn::DequeAppendLeft:
        case RtFn::DequeGet:
        case RtFn::DequeRotate:
        case RtFn::DequeExtend:
        case RtFn::DequeExtendLeft:
        case RtFn::OsChmod:
        case RtFn::OsAccess:
        case RtFn::OsMakedirs:
        case RtFn::OsPathSamefile:
        case RtFn::OsPathRelpath:
        case RtFn::PathRglob:
        case RtFn::RandGetrandbits:
        case RtFn::OsRename:
        case RtFn::TimeStrptime:
        case RtFn::OsRead:
        case RtFn::OsWrite:
        case RtFn::OsFdopen:
        case RtFn::OsGetenv:
        case RtFn::DateTimeField:
        case RtFn::DateTimeStrftime:
        case RtFn::TimeDeltaField:
        case RtFn::TimeDeltaCmp:
        case RtFn::TimeDeltaAdd:
        case RtFn::TimeDeltaSub:
        case RtFn::TimeDeltaMul:
        case RtFn::TimeDeltaFloorDivInt:
        case RtFn::TimeDeltaTrueDivInt:
        case RtFn::TimeDeltaFloorDivTD:
        case RtFn::TimeDeltaTrueDivTD:
        case RtFn::DateTimeReplace:
        case RtFn::DateTimeDiff:
        case RtFn::DateTimeCmp:
        case RtFn::PathJoin:
        case RtFn::PathWriteText:
        case RtFn::PathWriteBytes:
        case RtFn::PathGlob:
        case RtFn::PathRelativeTo:
        case RtFn::PathWithSuffix:
        case RtFn::PathWithName:
        case RtFn::PopenSendSignal:
        case RtFn::PopenCommunicate:
        case RtFn::AsyncioGather:
        case RtFn::AsyncioCreateTask:
        case RtFn::ChanNew:
        case RtFn::ChanSend:
        case RtFn::StrAddSlot:      // 0.845 B1：(str** slot, str b) -> void
        case RtFn::EhRaise:
        case RtFn::EhRaiseValueFrom:
        case RtFn::ExcClassIsA:        // P4：(name, cls)
        case RtFn::ExcSubclass:        // P4：(cls_a, cls_b)
        case RtFn::ExcClassValueNew:   // P4：(cls, msg|0)
        case RtFn::JsonDumpsAny:      // (value, indent)
        case RtFn::AnyContains:       // (hay, needle) unknown 上的 in（R20）
        case RtFn::ExcClassValueNewArgs: // P4：(cls, args)
        case RtFn::TimeStrftime:
        case RtFn::MethodCall0:        // P4：(obj, method)
            gen_rt_i2(in);
            break;
        case RtFn::TemplateNew:        // 0.567：(strings, interps)
        case RtFn::BufferGetI64:       // 0.536：(buffer*, i64 i)
        case RtFn::BufferGetF64:
            gen_rt_i2(in);
            break;
        case RtFn::BufferSetF64: {     // 0.537：(buffer*, i64 i, f64 v)
            gen_rt_i2f1(in);
            break;
        }
            break;
        case RtFn::FileSeek:
        case RtFn::RegexSearch:
        case RtFn::RegexFindAllGroupsStr:
        case RtFn::RegexFindAllStr:
        case RtFn::RegexFindIterStr:
        case RtFn::RegexSplit:
        case RtFn::GenSendOpt:
        case RtFn::GenThrowOpt:
        case RtFn::ListSet:
        case RtFn::ListInsert:   /* 0.303：(list*, i, v, heap) */
        case RtFn::DictSet:
        case RtFn::BufferNew:
        case RtFn::ListContains:
        case RtFn::ListContainsI64:
        case RtFn::ListContainsStr:
        case RtFn::ListEq:
        case RtFn::InterpNew:  // 0.567：(value, expr, conv, fmt)
        case RtFn::DictEq:
        case RtFn::ListSortedBy:
        case RtFn::ListSortByInplace:
        case RtFn::DictBump:
        case RtFn::DictTryGet:  // 实际在 gen_call_rt 特判发射，这里只为穷尽
            gen_rt_i4(in);
            break;
        case RtFn::GenSend:      /* R70：(gen*, sent, non_none) —— 未启动 send 检查 */
            gen_rt_i3(in);
            break;
        case RtFn::AnyNeg:
        case RtFn::AnyInvert:
            gen_rt_i2(in);
            break;
        case RtFn::IntFromBytes:
        case RtFn::AnyDictItems:  // P2：特判装填 (v, tag)
            gen_rt_i2(in);
            break;
        case RtFn::DictGetOr:
        case RtFn::DictRemove:
        case RtFn::RangeNew:
        case RtFn::ListCount:
        case RtFn::RegexCompile:
        case RtFn::RegexFindAll:
        case RtFn::RegexGroup:
        case RtFn::RegexStart:
        case RtFn::RegexEnd:
        case RtFn::RegexSpan:
        case RtFn::FileConfig:
        case RtFn::IntToBytes:
        case RtFn::IterChain:
        case RtFn::IterRepeat:
        case RtFn::IterPermutations:
        case RtFn::IterCombinations:
        case RtFn::IterCombinationsWR:
        case RtFn::CollCounter:
        case RtFn::ExcLeave:
        case RtFn::RandRandint:
        case RtFn::AttrGet:
        case RtFn::AttrSet:
        case RtFn::AttrHas:
        case RtFn::MethodRegister:  // P4：(qual, method, slot)
        case RtFn::DequeSet:
        case RtFn::DequeRemove:
        case RtFn::DequeCount:
        case RtFn::DequeIndex:
        case RtFn::DequeInsert:
        case RtFn::RandSample:
        case RtFn::RandChoices:
        case RtFn::PathReadText: /* R19：(path*, enc|0, errors|0) 文本解码读全 */
        case RtFn::TimeDeltaNew:
        case RtFn::DateTimeAddDelta:
        case RtFn::DateNew:
        case RtFn::BigPowMod:    /* (big*, big*, big*) */
        case RtFn::EhRaisePrep:  /* 方案 A 第二步：(type, msg, slot_addr) */
        case RtFn::EhRaisePrepValue:    /* (v, cause|0, slot_addr) */
        case RtFn::EhRaisePrepInstance: /* (inst, type, slot_addr) */
        case RtFn::AnyTypeIs:    /* (v, tag, code) */
        case RtFn::IterProduct:  /* (list*, kind, repeat) */
        case RtFn::SetCmp:       /* (set, set, op) */
        case RtFn::ListAppend:   /* (list*, v, heap) */
        case RtFn::SbAppend:     /* R30：(builder*, str* v, i64 unused) */
        case RtFn::DynCheck:     /* 0.904 B1：(v, kind, cid) -> void */
        case RtFn::BufferSetI64: /* 0.536：(buffer*, i64 i, v) */
        case RtFn::ListSort:     /* 0.312：(list*, kind, desc) */
        case RtFn::ListSelfSuffix: /* 0.849 B2：(list*, lo, hi) -> void */
        case RtFn::SortedList:   /* 0.312：(list*, kind, desc) */
        case RtFn::StrPartition: /* 0.952：(s, sep, from_right) -> tuple */
        // P3 tag 版（IR 实参 {op,a,b}）：gen_any_tagged 整段发射。
        case RtFn::IterZipLongestFill:   // (seqs, elem_kind, fill)
            gen_rt_i3(in);
            break;
        case RtFn::AnyArithT:
        case RtFn::AnyCmpT:
            gen_rt_i3(in);
            break;
        case RtFn::AnyBigBinary:
        case RtFn::AnyArith:     /* (op, a, b, desc_a, desc_b) */
        case RtFn::AnyCmp:
        case RtFn::ListIndex:    /* 0.952：(list, v, kind, start, stop) */
        case RtFn::MinMaxByKeys:     // (seq, keys, kind, desc, want_max)
            gen_rt_i5(in);
            break;
            gen_rt_i5(in);
            break;
        case RtFn::ClassNew:
        case RtFn::ListPrep:
        case RtFn::ListGet:
        case RtFn::AnyIndex:
        case RtFn::AnyDelIndex:
        case RtFn::ListSetLen:
        case RtFn::StrConcat:
        case RtFn::StrCharAt:
        case RtFn::StrCharAtCursor:
        case RtFn::BytesConcat:
        case RtFn::BytesRepeat:
        case RtFn::ClosureNew:
        case RtFn::DictGet:
        case RtFn::DictSetDefaultFactory:
        case RtFn::DictContains:
        case RtFn::DictVersion:
        case RtFn::DictKeyAt:
        case RtFn::IsInstanceClass:
        case RtFn::StrContains:
        case RtFn::StrLenBytes:
        case RtFn::StrEncode:
        case RtFn::BytesDecode:
        case RtFn::DictUpdate:
        case RtFn::ListExtend:
        case RtFn::ListInplaceRepeat:
        case RtFn::SetUnion:
        case RtFn::SetIntersect:
        case RtFn::SetDifference:
        case RtFn::SetSymDiff:
        case RtFn::SetIntersectUpdate:
        case RtFn::SetDifferenceUpdate:
        case RtFn::SetSymdiffUpdate:
        case RtFn::ListDelIndex:
        case RtFn::ListSumI64:
        case RtFn::IsInstance:
        case RtFn::ObjClassId:
        case RtFn::IsNamedClass:
        case RtFn::IsInstanceOf:
        case RtFn::IsException:
        case RtFn::StrEqUnknown:
        case RtFn::ComplexEqUnknown:
        case RtFn::StrToI64:
        case RtFn::IntToBase:
        case RtFn::UIntToBase:  // P1 u64：与 IntToBase 同形（值 + 进制）
        case RtFn::RoundI64:
        case RtFn::CpyCall:
        case RtFn::FuncReduce:
        case RtFn::StrPercentFormat:
        case RtFn::RegexSearchStr:
        case RtFn::RegexSub:
        case RtFn::RegexSubn:
        case RtFn::RegexSubnStr:
        case RtFn::RegexSubFn:
        case RtFn::RegexSplitStr:
        case RtFn::ListSlice:
        case RtFn::ListSliceDel:
        case RtFn::StrSlice:
        case RtFn::BytesSlice:
        case RtFn::RandRange:
        case RtFn::PathMkdir:
        case RtFn::ListFill:     /* (list*, v, n, heap) */
            gen_rt_i4(in);
            break;
        case RtFn::DictNew:
        case RtFn::SetFromList:
        case RtFn::StrMethod:
        case RtFn::BytesMethod:
        case RtFn::ListCopyRange:
        case RtFn::ListSliceReuseDo:
        case RtFn::JsonDumps:
        case RtFn::JsonDump:
            gen_rt_i5(in);
            break;
        case RtFn::JsonLoad:
            gen_rt_i1(in);
            break;
        case RtFn::JsonDumpsAnyF:   // (value, indent, flags)
            gen_rt_i3(in);
            break;
        case RtFn::JsonDumpAny:     // (value, file*, indent, flags)
            gen_rt_i4(in);
            break;
        case RtFn::JsonLoads:
        case RtFn::RegexSubStr:
        case RtFn::DictFromPairs:
        case RtFn::DateTimeNew:
        case RtFn::PopenNew:
            gen_rt_i6(in);
            break;
        case RtFn::JsonParse:  // (text) -> unknown
            gen_rt_i1(in);
            break;
        case RtFn::JsonOp:  // (op, a, b, c) -> i64
            gen_rt_i4(in);
            break;
        case RtFn::FileOpen:
            // (path, fd, mode, buffering, newline, closefd) —— 六个实参。
            // 原来误放在 i4 组：newline/closefd 没进寄存器，运行时读到的是
            // 上一次调用留下的垃圾（newline 恒 0 → 写侧换行翻译从不生效，
            // closefd 随机）—— 这就是 N2。
            gen_rt_i6(in);
            break;
        case RtFn::AsyncioSleep:
        case RtFn::StrFromF64:
        case RtFn::PrintF64:
        case RtFn::MathSqrt:
        case RtFn::MathFloor:
        case RtFn::MathCeil:
        case RtFn::MathFabs:
        case RtFn::MathSin:
        case RtFn::MathCos:
        case RtFn::MathTan:
        case RtFn::MathLog2:
        case RtFn::MathLog10:
        case RtFn::MathExp:
        case RtFn::MathDegrees:
        case RtFn::MathRadians:
        case RtFn::MathTrunc:
        case RtFn::MathIsnan:
        case RtFn::MathIsinf:
        case RtFn::MathIsfinite:
        case RtFn::MathAcos:
        case RtFn::MathAsin:
        case RtFn::MathAtan:
        case RtFn::MathAcosh:
        case RtFn::MathAsinh:
        case RtFn::MathAtanh:
        case RtFn::MathCbrt:
        case RtFn::MathCosh:
        case RtFn::MathSinh:
        case RtFn::MathTanh:
        case RtFn::MathExp2:
        case RtFn::MathExpm1:
        case RtFn::MathLog1p:
        case RtFn::AnyEncodeF64:
        case RtFn::AnyFromF64:
        case RtFn::MathErf:
        case RtFn::MathErfc:
        case RtFn::MathGamma:
        case RtFn::MathLgamma:
        case RtFn::FloatAsRatio:
        case RtFn::FloatIsInteger:
        case RtFn::FloatHex:
        case RtFn::MathUlp:
        case RtFn::MathFrexp:
        case RtFn::MathModf:
        case RtFn::HashF64:
        case RtFn::TimeSleep:
        case RtFn::TimeLocaltime:
        case RtFn::TimeGmtime:
        case RtFn::SysFloatInfoF:
        case RtFn::RandGParetovariate:
        case RtFn::AsyncTimeoutNew:
            gen_rt_f1(in);
            break;
        case RtFn::MathIsclose:   /* (a, b, rel_tol, abs_tol) 真正的四参 */
            gen_rt_f4(in);
            break;
        case RtFn::ComplexNew:
        case RtFn::MathPow:
        case RtFn::MathFmod:
        case RtFn::MathAtan2:
        case RtFn::MathHypot:
        case RtFn::MathCopysign:
        case RtFn::MathNextafter:
        case RtFn::MathRemainder:
        case RtFn::MathLog:
        case RtFn::RandGUniform:
        case RtFn::RandGNormalvariate:
        case RtFn::RandGGammavariate:
        case RtFn::RandGBetavariate:
        case RtFn::RandGLognormvariate:
        case RtFn::RandGWeibullvariate:
            gen_rt_f2(in);
            break;
        case RtFn::MathFma:
            gen_rt_f3(in);
            break;
        case RtFn::ListContainsF64:
        case RtFn::ListSumF64:
        case RtFn::RangeSumF64:
        case RtFn::AsyncioWaitFor:
        case RtFn::RandExpovariate:
        case RtFn::PopenWait:
        case RtFn::ChanSendF:
            gen_rt_i1f1(in);
            break;
        case RtFn::RandUniform:
        case RtFn::RandGauss:
            gen_rt_i1f2(in);
            break;
        case RtFn::RandTriangular:
            gen_rt_i1f3(in);
            break;
        case RtFn::FmtF64:
        case RtFn::RoundF64:
        case RtFn::MathLdexp:
            gen_rt_f1i1(in);
            break;
        case RtFn::DictPop:
        case RtFn::ListSliceAssign:
        case RtFn::SuperLookup:
            gen_rt_i4opt5(in);
            break;
        case RtFn::FuncReduceF:
            gen_rt_reduce_f(in);
            break;
        case RtFn::SubprocessRun:
            gen_rt_subprocess_run(in);
            break;
        // ── P3 big：指针/整数实参走整型寄存器，f64 实参走 xmm ──────
        case RtFn::BigFromU64:
        case RtFn::BigFromI64:
        case RtFn::BigToI64:
        case RtFn::BigToF64:
        case RtFn::BigTruth:
        case RtFn::BigNeg:
        case RtFn::BigAbs:
        case RtFn::BigNot:
        case RtFn::BigStr:
        case RtFn::AnyToBig:
            gen_rt_i1(in);
            break;
        case RtFn::BigFromStr:
        case RtFn::BigAdd:
        case RtFn::BigSub:
        case RtFn::BigMul:
        case RtFn::BigFloorDiv:
        case RtFn::BigMod:
        case RtFn::BigPow:
        case RtFn::BigRound:   // (big*, int64)
        case RtFn::BigTrueDiv:
        case RtFn::BigCmp:
        case RtFn::BigEq:
        case RtFn::BigAnd:
        case RtFn::BigOr:
        case RtFn::BigXor:
        case RtFn::BigLShift:
        case RtFn::BigRShift:
        case RtFn::BigToBase:
        case RtFn::AnySetIndex:
            gen_rt_i3(in);
            break;
        case RtFn::OsOpen:
        case RtFn::OsLseek:
            gen_rt_i3(in);
            break;
        // net 模块（0.735）：全部机器字/指针实参，无浮点。
        case RtFn::NetSocket:
        case RtFn::NetSocketpair:
        case RtFn::NetSocketDgram:
        case RtFn::NetGethostname:
            gen_rt_none(in);
            break;
        case RtFn::NetBind:
        case RtFn::NetConnect:
            gen_rt_i3(in);
            break;
        case RtFn::DynGetAttr:  // (obj, name) -> unknown
        case RtFn::DynGetAttrNeed:  // (obj, name) -> unknown（完整解析，缺属性抛）
        case RtFn::DynHasAttr:      // (obj, name) -> bool（完整解析）
        case RtFn::NetListen:
        case RtFn::NetSend:
        case RtFn::NetSendAll:
        case RtFn::NetRecv:
        case RtFn::NetSetNonblocking:
        case RtFn::NetShutdown:
        case RtFn::NetWaitReadable:
        case RtFn::NetWaitWritable:
            gen_rt_i2(in);
            break;
        case RtFn::NetAccept:
        case RtFn::NetClose:
        case RtFn::NetGetsocknamePort:
        case RtFn::NetGetpeernameHost:
        case RtFn::NetGetsocknameHost:
        case RtFn::NetResolve:
            gen_rt_i1(in);
            break;
        case RtFn::NetSendTo:
        case RtFn::NetSetSockoptInt:
            gen_rt_i4(in);
            break;
        case RtFn::DynResolveSite:  // (site, obj, name, argc, adapter) -> closure code
            gen_rt_i5(in);
            break;
        case RtFn::NetRecvFrom:
            gen_rt_i2(in);
            break;
        case RtFn::DynSetAttr:  // (obj, name, value) -> void
        case RtFn::DynAttrGet:   // P5：(obj, name, __getattr__ 槽) -> unknown
        case RtFn::DynAttrGetF:  // P5：同上，返回 double 位模式（静态 float 域）
        case RtFn::DynGetAttrOr: // P5 收尾：(obj, name, dflt) -> unknown（完整解析）
        case RtFn::NetGetSockoptInt:
            gen_rt_i3(in);
            break;
        case RtFn::DynCallKw:  // (obj, name, npos, nkw, vals, kwnames) -> unknown
            gen_rt_i6(in);
            break;
        case RtFn::BigFmt:
            gen_rt_i2(in);
            break;
        case RtFn::BigFromF64:
            gen_rt_f1(in);
            break;
        case RtFn::BigCmpF64:
            gen_rt_i1f1(in);
            break;
    }
}

}  // namespace pyadamas
